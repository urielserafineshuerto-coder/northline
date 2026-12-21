//! Offline, read-only market-quality scoring core.
//!
//! This crate deliberately has no HTTP client, signer, wallet, or order API.
//! A future venue adapter must remain a separate, explicitly invoked read-only
//! layer and feed complete snapshots into [`scan_snapshot`].

use std::collections::{BTreeMap, HashSet};
use std::fmt::{self, Write as FmtWrite};

const SCALE: i128 = 1_000_000_000_000_000_000;
const SCALE_U128: u128 = SCALE as u128;
const ONE: Decimal = Decimal(SCALE);
const ZERO: Decimal = Decimal(0);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ScanError(pub String);

impl fmt::Display for ScanError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for ScanError {}

fn error(message: impl Into<String>) -> ScanError {
    ScanError(message.into())
}

/// Exact fixed-point decimal with 18 fractional digits and checked arithmetic.
///
/// All market prices, shares, notionals, and score components stay in integer
/// arithmetic. Multiplication uses a small internal 256-bit intermediate so
/// ordinary price × share values do not overflow `i128` before rescaling.
#[derive(Debug, Copy, Clone, Default, PartialEq, Eq, PartialOrd, Ord)]
pub struct Decimal(i128);

impl Decimal {
    pub const fn zero() -> Self {
        Self(0)
    }

    pub const fn one() -> Self {
        Self(SCALE)
    }

    pub const fn from_raw(raw: i128) -> Self {
        Self(raw)
    }

    pub fn from_integer(value: i128) -> Result<Self, ScanError> {
        value
            .checked_mul(SCALE)
            .map(Self)
            .ok_or_else(|| error("integer is outside the supported decimal range"))
    }

    pub fn parse(value: &str) -> Result<Self, ScanError> {
        let text = value.trim();
        if text.is_empty() {
            return Err(error("decimal cannot be empty"));
        }
        let (negative, body) = if let Some(rest) = text.strip_prefix('-') {
            (true, rest)
        } else if let Some(rest) = text.strip_prefix('+') {
            (false, rest)
        } else {
            (false, text)
        };
        if body.is_empty() {
            return Err(error("decimal requires digits"));
        }
        let mut parts = body.split('.');
        let whole_text = parts.next().unwrap_or_default();
        let fraction_text = parts.next().unwrap_or_default();
        if parts.next().is_some()
            || (!whole_text.is_empty() && !whole_text.bytes().all(|b| b.is_ascii_digit()))
            || (!fraction_text.is_empty() && !fraction_text.bytes().all(|b| b.is_ascii_digit()))
            || (whole_text.is_empty() && fraction_text.is_empty())
        {
            return Err(error(format!("invalid decimal: {value}")));
        }
        if fraction_text.len() > 18 {
            return Err(error("decimal supports at most 18 fractional digits"));
        }
        let whole = if whole_text.is_empty() {
            0
        } else {
            whole_text
                .parse::<i128>()
                .map_err(|_| error("decimal whole part is out of range"))?
        };
        let fraction = if fraction_text.is_empty() {
            0
        } else {
            fraction_text
                .parse::<i128>()
                .map_err(|_| error("decimal fractional part is out of range"))?
        };
        let padding = pow10_i128((18 - fraction_text.len()) as u32)
            .ok_or_else(|| error("decimal scale overflow"))?;
        let magnitude = whole
            .checked_mul(SCALE)
            .and_then(|n| n.checked_add(fraction.checked_mul(padding)?))
            .ok_or_else(|| error("decimal is outside the supported range"))?;
        if negative {
            magnitude
                .checked_neg()
                .map(Self)
                .ok_or_else(|| error("decimal is outside the supported range"))
        } else {
            Ok(Self(magnitude))
        }
    }

    pub fn checked_add(self, other: Self) -> Result<Self, ScanError> {
        self.0
            .checked_add(other.0)
            .map(Self)
            .ok_or_else(|| error("decimal addition overflow"))
    }

    pub fn checked_sub(self, other: Self) -> Result<Self, ScanError> {
        self.0
            .checked_sub(other.0)
            .map(Self)
            .ok_or_else(|| error("decimal subtraction overflow"))
    }

    pub fn checked_mul(self, other: Self) -> Result<Self, ScanError> {
        let magnitude = mul_div_unsigned(self.0.unsigned_abs(), other.0.unsigned_abs(), SCALE_U128)
            .ok_or_else(|| error("decimal multiplication overflow"))?;
        signed_decimal(magnitude, (self.0 < 0) ^ (other.0 < 0))
    }

    pub fn checked_div(self, other: Self) -> Result<Self, ScanError> {
        if other.0 == 0 {
            return Err(error("division by zero"));
        }
        let magnitude = mul_div_unsigned(
            self.0.unsigned_abs(),
            SCALE_U128,
            other.0.unsigned_abs(),
        )
        .ok_or_else(|| error("decimal division overflow"))?;
        signed_decimal(magnitude, (self.0 < 0) ^ (other.0 < 0))
    }

    pub fn is_positive(self) -> bool {
        self.0 > 0
    }

    pub fn is_negative(self) -> bool {
        self.0 < 0
    }

    /// Match the Python scanner's two-decimal displayed score using ties-to-even.
    fn rounded_hundredth(self) -> Self {
        let quantum = SCALE / 100;
        let remainder = self.0 % quantum;
        let absolute_remainder = remainder.unsigned_abs();
        let half = (quantum / 2) as u128;
        if absolute_remainder < half {
            return Self(self.0 - remainder);
        }
        let base = self.0 - remainder;
        let odd_hundredth = (base / quantum) % 2 != 0;
        if absolute_remainder > half || odd_hundredth {
            Self(base + if self.0 < 0 { -quantum } else { quantum })
        } else {
            Self(base)
        }
    }

    fn to_plain_string(self) -> String {
        let magnitude = self.0.unsigned_abs();
        let whole = magnitude / SCALE_U128;
        let fraction = magnitude % SCALE_U128;
        let sign = if self.0 < 0 { "-" } else { "" };
        if fraction == 0 {
            return format!("{sign}{whole}");
        }
        let mut fraction_text = format!("{fraction:018}");
        while fraction_text.ends_with('0') {
            fraction_text.pop();
        }
        format!("{sign}{whole}.{fraction_text}")
    }
}

impl fmt::Display for Decimal {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.to_plain_string())
    }
}

fn signed_decimal(magnitude: u128, negative: bool) -> Result<Decimal, ScanError> {
    if negative {
        let min_magnitude = (i128::MAX as u128) + 1;
        if magnitude == min_magnitude {
            Ok(Decimal(i128::MIN))
        } else if magnitude <= i128::MAX as u128 {
            Ok(Decimal(-(magnitude as i128)))
        } else {
            Err(error("decimal result is outside the supported range"))
        }
    } else if magnitude <= i128::MAX as u128 {
        Ok(Decimal(magnitude as i128))
    } else {
        Err(error("decimal result is outside the supported range"))
    }
}

fn pow10_i128(power: u32) -> Option<i128> {
    let mut value = 1_i128;
    for _ in 0..power {
        value = value.checked_mul(10)?;
    }
    Some(value)
}

/// Returns floor(a*b/divisor), failing if the quotient does not fit u128.
fn mul_div_unsigned(a: u128, b: u128, divisor: u128) -> Option<u128> {
    if divisor == 0 {
        return None;
    }
    let a0 = (a as u64) as u128;
    let a1 = (a >> 64) as u64 as u128;
    let b0 = (b as u64) as u128;
    let b1 = (b >> 64) as u64 as u128;

    let p00 = a0 * b0;
    let p01 = a0 * b1;
    let p10 = a1 * b0;
    let p11 = a1 * b1;

    let middle = (p00 >> 64) + (p01 as u64 as u128) + (p10 as u64 as u128);
    let upper = (p01 >> 64) + (p10 >> 64) + (p11 as u64 as u128) + (middle >> 64);
    let high = (p11 >> 64) + (upper >> 64);
    let limbs = [
        p00 as u64,
        middle as u64,
        upper as u64,
        high as u64,
    ];

    let mut remainder = 0_u128;
    let mut quotient = 0_u128;
    for bit_index in (0..256).rev() {
        let bit = (limbs[bit_index / 64] >> (bit_index % 64)) & 1;
        remainder = remainder.checked_mul(2)?.checked_add(bit as u128)?;
        if remainder >= divisor {
            remainder -= divisor;
            if bit_index >= 128 {
                return None;
            }
            quotient |= 1_u128 << bit_index;
        }
    }
    Some(quotient)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ScannerConfig {
    pub market_limit: usize,
    pub page_size: usize,
    pub markets_per_cycle: usize,
    pub depth_levels: usize,
    pub max_staleness_ms: u64,
    pub target_depth_usd: Decimal,
    pub target_spread: Decimal,
    pub max_spread: Decimal,
    pub min_balanced_depth_usd: Decimal,
    pub allowed_assets: Vec<String>,
}

impl Default for ScannerConfig {
    fn default() -> Self {
        Self {
            market_limit: 10_000,
            page_size: 100,
            markets_per_cycle: 10_000,
            depth_levels: 3,
            max_staleness_ms: 2_500,
            target_depth_usd: Decimal::parse("100").expect("static decimal"),
            target_spread: Decimal::parse("0.10").expect("static decimal"),
            max_spread: Decimal::parse("0.10").expect("static decimal"),
            min_balanced_depth_usd: Decimal::parse("100").expect("static decimal"),
            allowed_assets: vec!["*".to_string()],
        }
    }
}

impl ScannerConfig {
    fn allows_all_assets(&self) -> bool {
        self.allowed_assets.len() == 1 && self.allowed_assets[0].trim() == "*"
    }

    pub fn validate(&self) -> Result<(), ScanError> {
        if !(1..=10_000).contains(&self.market_limit) {
            return Err(error("market_limit must be between 1 and 10000"));
        }
        if !(1..=100).contains(&self.page_size) {
            return Err(error("page_size must be between 1 and 100"));
        }
        if !(1..=self.market_limit).contains(&self.markets_per_cycle) {
            return Err(error("markets_per_cycle must be within market_limit"));
        }
        if self.depth_levels == 0 || self.max_staleness_ms == 0 {
            return Err(error("depth_levels and max_staleness_ms must be positive"));
        }
        for (name, value) in [
            ("target_depth_usd", self.target_depth_usd),
            ("target_spread", self.target_spread),
            ("max_spread", self.max_spread),
            ("min_balanced_depth_usd", self.min_balanced_depth_usd),
        ] {
            if !value.is_positive() {
                return Err(error(format!("{name} must be positive")));
            }
        }
        if self.allowed_assets.is_empty() {
            return Err(error("allowed_assets cannot be empty"));
        }
        if !self.allows_all_assets() {
            let normalized: Vec<String> = self
                .allowed_assets
                .iter()
                .map(|asset| asset.trim().to_ascii_uppercase())
                .collect();
            let unique: HashSet<&str> = normalized.iter().map(String::as_str).collect();
            if normalized.iter().any(|asset| {
                asset.is_empty()
                    || !asset.chars().all(|character| character.is_ascii_alphanumeric())
                    || asset == "*"
            }) || unique.len() != normalized.len()
            {
                return Err(error("allowed_assets must be ('*',) or unique alphanumeric symbols"));
            }
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Market {
    pub market_id: u64,
    pub title: String,
    /// Structured upstream symbol only; titles are never parsed as identity.
    pub underlying: String,
    pub status: String,
    pub active: Option<bool>,
    pub resolved: bool,
    pub decimal_precision: u8,
    pub category_slug: String,
}

impl Market {
    fn is_open_and_eligible(&self, config: &ScannerConfig) -> bool {
        if self.market_id == 0 || self.resolved || self.decimal_precision > 18 {
            return false;
        }
        if self.active == Some(false) {
            return false;
        }
        let status = self.status.trim().to_ascii_uppercase();
        let open_status = matches!(
            status.as_str(),
            "REGISTERED" | "OPEN" | "ACTIVE" | "UNPAUSED" | "TRADING" | "PRICE_PROPOSED" | "PRICE_DISPUTED"
        );
        if !status.is_empty() && !open_status {
            return false;
        }
        if self.active != Some(true) && !open_status {
            return false;
        }
        let underlying = normalize_asset_symbol(&self.underlying);
        if underlying.is_empty() {
            return false;
        }
        config.allows_all_assets()
            || config
                .allowed_assets
                .iter()
                .any(|asset| asset.trim().eq_ignore_ascii_case(&underlying))
    }
}

/// Normalize a structured exchange/feed symbol; never infer from a market title.
pub fn normalize_asset_symbol(value: &str) -> String {
    let mut symbol = value.trim().to_ascii_uppercase();
    if let Some((head, tail)) = symbol.rsplit_once(':') {
        symbol = if head.contains('/') {
            head.to_string()
        } else {
            tail.to_string()
        };
    }
    for separator in ['/', '-', '_'] {
        if let Some((base, _)) = symbol.split_once(separator) {
            return base.chars().filter(|character| character.is_ascii_alphanumeric()).collect();
        }
    }
    let compact: String = symbol.chars().filter(char::is_ascii_alphanumeric).collect();
    for quote in ["BUSD", "USDT", "USDC", "FDUSD", "TUSD", "USD"] {
        if compact.ends_with(quote) && compact.len() > quote.len() {
            return compact[..compact.len() - quote.len()].to_string();
        }
    }
    compact
}

#[derive(Debug, Copy, Clone, PartialEq, Eq)]
pub struct PriceLevel {
    pub price: Decimal,
    pub shares: Decimal,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OrderBook {
    pub market_id: u64,
    pub timestamp_ms: i64,
    pub decimal_precision: u8,
    /// Best bid first, descending price.
    pub bids: Vec<PriceLevel>,
    /// Best ask first, ascending price.
    pub asks: Vec<PriceLevel>,
}

impl OrderBook {
    fn validate(&self, market: &Market) -> Result<(), ScanError> {
        if self.market_id != market.market_id {
            return Err(error("orderbook market ID does not match selected market"));
        }
        if self.decimal_precision != market.decimal_precision || self.decimal_precision > 18 {
            return Err(error("orderbook precision does not match market metadata"));
        }
        if self.timestamp_ms <= 0 {
            return Err(error("missing or invalid venue update timestamp"));
        }
        if self.bids.is_empty() || self.asks.is_empty() {
            return Err(error("missing bid or ask side"));
        }
        let tick = pow10_i128((18 - self.decimal_precision) as u32)
            .ok_or_else(|| error("invalid decimal precision"))?;
        for (side_name, levels) in [("bid", &self.bids), ("ask", &self.asks)] {
            let mut previous: Option<Decimal> = None;
            for level in levels {
                if level.price <= ZERO || level.price >= ONE || !level.shares.is_positive() {
                    return Err(error(format!("invalid {side_name} level price/size")));
                }
                if level.price.0 % tick != 0 {
                    return Err(error(format!("{side_name} price violates tick precision")));
                }
                if let Some(previous_price) = previous {
                    let incorrectly_ordered = if side_name == "bid" {
                        level.price > previous_price
                    } else {
                        level.price < previous_price
                    };
                    if incorrectly_ordered {
                        return Err(error(format!("{side_name} levels are not best-first")));
                    }
                }
                previous = Some(level.price);
            }
        }
        if self.bids[0].price >= self.asks[0].price {
            return Err(error("crossed book: best bid is at or above best ask"));
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct QualitySignal {
    pub market_id: u64,
    pub title: String,
    pub underlying: String,
    pub category_slug: String,
    pub quality_score: Decimal,
    pub quality_tier: &'static str,
    pub best_bid: Decimal,
    pub best_ask: Decimal,
    pub spread: Decimal,
    pub spread_bps: Decimal,
    pub bid_depth_usd: Decimal,
    pub ask_depth_usd: Decimal,
    pub balanced_depth_usd: Decimal,
    pub book_age_ms: u64,
    pub spread_points: Decimal,
    pub depth_points: Decimal,
    pub freshness_points: Decimal,
    pub meets_quality_criteria: bool,
    pub criteria_failures: Vec<String>,
    pub reasons: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Alert {
    pub market_id: Option<u64>,
    pub kind: String,
    pub detail: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ScanDiagnostics {
    pub markets_listed: usize,
    pub eligible_markets: usize,
    pub markets_selected: usize,
    pub markets_scanned: usize,
    pub markets_scored: usize,
    pub markets_meeting_quality_criteria: usize,
    pub markets_below_quality_criteria: usize,
    pub coverage_ratio: Decimal,
    pub coverage_complete: bool,
    pub scan_offset: usize,
    pub next_scan_offset: usize,
    pub universe_truncated: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ScanResult {
    pub diagnostics: ScanDiagnostics,
    pub signals: Vec<QualitySignal>,
    pub alerts: Vec<Alert>,
}

impl ScanResult {
    /// JSON output with decimal values represented as strings to avoid float loss.
    pub fn to_json(&self) -> String {
        let mut output = String::new();
        let d = &self.diagnostics;
        let _ = write!(
            output,
            "{{\"summary\":{{\"mode\":\"Deterministic\",\"read_only\":true,\"orders_submitted\":0,\"markets_listed\":{},\"eligible_markets\":{},\"markets_selected\":{},\"markets_scanned\":{},\"markets_scored\":{},\"markets_meeting_quality_criteria\":{},\"markets_below_quality_criteria\":{},\"coverage_ratio\":{},\"coverage_complete\":{},\"scan_offset\":{},\"next_scan_offset\":{},\"universe_truncated\":{}}},\"signals\":[",
            d.markets_listed,
            d.eligible_markets,
            d.markets_selected,
            d.markets_scanned,
            d.markets_scored,
            d.markets_meeting_quality_criteria,
            d.markets_below_quality_criteria,
            json_quote(&d.coverage_ratio.to_plain_string()),
            d.coverage_complete,
            d.scan_offset,
            d.next_scan_offset,
            d.universe_truncated,
        );
        for (index, signal) in self.signals.iter().enumerate() {
            if index > 0 {
                output.push(',');
            }
            let _ = write!(
                output,
                "{{\"market_id\":{},\"title\":{},\"underlying\":{},\"category_slug\":{},\"quality_score\":{},\"quality_tier\":{},\"best_bid\":{},\"best_ask\":{},\"spread\":{},\"spread_bps\":{},\"bid_depth_usd\":{},\"ask_depth_usd\":{},\"balanced_depth_usd\":{},\"book_age_ms\":{},\"meets_quality_criteria\":{},\"criteria_failures\":[",
                signal.market_id,
                json_quote(&signal.title),
                json_quote(&signal.underlying),
                json_quote(&signal.category_slug),
                json_quote(&signal.quality_score.rounded_hundredth().to_plain_string()),
                json_quote(signal.quality_tier),
                json_quote(&signal.best_bid.to_plain_string()),
                json_quote(&signal.best_ask.to_plain_string()),
                json_quote(&signal.spread.to_plain_string()),
                json_quote(&signal.spread_bps.to_plain_string()),
                json_quote(&signal.bid_depth_usd.to_plain_string()),
                json_quote(&signal.ask_depth_usd.to_plain_string()),
                json_quote(&signal.balanced_depth_usd.to_plain_string()),
                signal.book_age_ms,
                signal.meets_quality_criteria,
            );
            for (failure_index, failure) in signal.criteria_failures.iter().enumerate() {
                if failure_index > 0 {
                    output.push(',');
                }
                output.push_str(&json_quote(failure));
            }
            output.push_str("],\"reasons\":[");
            for (reason_index, reason) in signal.reasons.iter().enumerate() {
                if reason_index > 0 {
                    output.push(',');
                }
                output.push_str(&json_quote(reason));
            }
            let _ = write!(
                output,
                "],\"score_components\":{{\"spread_points\":{},\"depth_points\":{},\"freshness_points\":{}}}}}",
                json_quote(&signal.spread_points.rounded_hundredth().to_plain_string()),
                json_quote(&signal.depth_points.rounded_hundredth().to_plain_string()),
                json_quote(&signal.freshness_points.rounded_hundredth().to_plain_string()),
            );
        }
        output.push_str("],\"alerts\":[");
        for (index, alert) in self.alerts.iter().enumerate() {
            if index > 0 {
                output.push(',');
            }
            let market_id = alert
                .market_id
                .map(|id| id.to_string())
                .unwrap_or_else(|| "null".to_string());
            let _ = write!(
                output,
                "{{\"market_id\":{market_id},\"kind\":{},\"detail\":{}}}",
                json_quote(&alert.kind),
                json_quote(&alert.detail),
            );
        }
        output.push_str("]}");
        output
    }
}

fn json_quote(value: &str) -> String {
    let mut output = String::with_capacity(value.len() + 2);
    output.push('"');
    for character in value.chars() {
        match character {
            '"' => output.push_str("\\\""),
            '\\' => output.push_str("\\\\"),
            '\n' => output.push_str("\\n"),
            '\r' => output.push_str("\\r"),
            '\t' => output.push_str("\\t"),
            character if character <= '\u{001f}' => {
                let _ = write!(output, "\\u{:04x}", character as u32);
            }
            other => output.push(other),
        }
    }
    output.push('"');
    output
}

pub fn scan_snapshot(
    markets: &[Market],
    books: &[OrderBook],
    config: &ScannerConfig,
    now_ms: i64,
    scan_offset: usize,
    source_universe_truncated: bool,
) -> Result<ScanResult, ScanError> {
    config.validate()?;
    if now_ms <= 0 {
        return Err(error("now_ms must be a positive UTC millisecond timestamp"));
    }

    let listed_count = markets.len();
    let capped = listed_count > config.market_limit;
    let universe_truncated = source_universe_truncated || capped;
    let mut alerts = Vec::new();
    let mut eligible = Vec::new();
    let mut seen_market_ids = HashSet::new();

    for market in markets.iter().take(config.market_limit) {
        if !seen_market_ids.insert(market.market_id) {
            alerts.push(Alert {
                market_id: Some(market.market_id),
                kind: "duplicate_market".to_string(),
                detail: "Duplicate market ID omitted from this scan".to_string(),
            });
            continue;
        }
        if market.is_open_and_eligible(config) {
            eligible.push(market);
        }
    }
    if capped {
        alerts.push(Alert {
            market_id: None,
            kind: "universe_truncated".to_string(),
            detail: format!("Market input exceeds configured cap {}", config.market_limit),
        });
    }

    let book_input_capped = books.len() > config.market_limit;
    if book_input_capped {
        alerts.push(Alert {
            market_id: None,
            kind: "book_input_truncated".to_string(),
            detail: format!("Orderbook input exceeds configured cap {}", config.market_limit),
        });
    }
    let mut book_by_id = BTreeMap::new();
    for book in books.iter().take(config.market_limit) {
        if book_by_id.insert(book.market_id, book).is_some() {
            alerts.push(Alert {
                market_id: Some(book.market_id),
                kind: "duplicate_book".to_string(),
                detail: "Duplicate orderbook snapshot omitted; first snapshot retained".to_string(),
            });
            // BTreeMap::insert replaced the earlier value; restore a deterministic first-wins rule.
            let first = books
                .iter()
                .find(|candidate| candidate.market_id == book.market_id)
                .expect("inserted book exists");
            book_by_id.insert(book.market_id, first);
        }
    }

    let eligible_count = eligible.len();
    let start = if eligible_count == 0 {
        0
    } else {
        scan_offset % eligible_count
    };
    let selected_count = config.markets_per_cycle.min(eligible_count);
    let mut selected = Vec::with_capacity(selected_count);
    for index in 0..selected_count {
        selected.push(eligible[(start + index) % eligible_count]);
    }

    let mut signals = Vec::new();
    let mut scanned_count = 0;
    for market in selected.iter().copied() {
        match book_by_id.get(&market.market_id) {
            None => alerts.push(Alert {
                market_id: Some(market.market_id),
                kind: "market_data_missing".to_string(),
                detail: "No full orderbook snapshot supplied for selected market".to_string(),
            }),
            Some(book) => {
                scanned_count += 1;
                match book.validate(market) {
                    Err(problem) => {
                        let kind = if problem.0.contains("crossed book") {
                            "crossed"
                        } else if problem.0.contains("timestamp") {
                            "stale"
                        } else {
                            "invalid_book"
                        };
                        alerts.push(Alert {
                            market_id: Some(market.market_id),
                            kind: kind.to_string(),
                            detail: problem.to_string(),
                        });
                    }
                    Ok(()) => {
                        let age_ms = now_ms.abs_diff(book.timestamp_ms);
                        if age_ms > config.max_staleness_ms {
                            alerts.push(Alert {
                                market_id: Some(market.market_id),
                                kind: "stale".to_string(),
                                detail: format!(
                                    "Book age/skew {age_ms} ms exceeds {} ms",
                                    config.max_staleness_ms
                                ),
                            });
                            continue;
                        }
                        match score_market(market, book, age_ms, config) {
                            Ok(signal) => signals.push(signal),
                            Err(problem) => alerts.push(Alert {
                                market_id: Some(market.market_id),
                                kind: "invalid_book".to_string(),
                                detail: problem.to_string(),
                            }),
                        }
                    }
                }
            }
        }
    }

    signals.sort_by(|left, right| {
        right
            .quality_score
            .cmp(&left.quality_score)
            .then_with(|| left.spread.cmp(&right.spread))
            .then_with(|| right.balanced_depth_usd.cmp(&left.balanced_depth_usd))
            .then_with(|| left.book_age_ms.cmp(&right.book_age_ms))
            .then_with(|| left.market_id.cmp(&right.market_id))
    });

    let score_count = signals.len();
    let criteria_met = signals
        .iter()
        .filter(|signal| signal.meets_quality_criteria)
        .count();
    let below = score_count - criteria_met;
    let coverage_ratio = if eligible_count == 0 {
        ONE
    } else {
        Decimal::from_integer(score_count as i128)?.checked_div(Decimal::from_integer(eligible_count as i128)?)?
    };
    let next_scan_offset = if eligible_count == 0 {
        0
    } else {
        (start + selected_count) % eligible_count
    };
    let coverage_complete = !universe_truncated
        && !book_input_capped
        && selected_count >= eligible_count
        && score_count >= selected_count;

    Ok(ScanResult {
        diagnostics: ScanDiagnostics {
            markets_listed: listed_count,
            eligible_markets: eligible_count,
            markets_selected: selected_count,
            markets_scanned: scanned_count,
            markets_scored: score_count,
            markets_meeting_quality_criteria: criteria_met,
            markets_below_quality_criteria: below,
            coverage_ratio,
            coverage_complete,
            scan_offset: start,
            next_scan_offset,
            universe_truncated,
        },
        signals,
        alerts,
    })
}

fn score_market(
    market: &Market,
    book: &OrderBook,
    age_ms: u64,
    config: &ScannerConfig,
) -> Result<QualitySignal, ScanError> {
    let best_bid = book.bids[0].price;
    let best_ask = book.asks[0].price;
    let spread = best_ask.checked_sub(best_bid)?;
    let midpoint = best_bid.checked_add(best_ask)?.checked_div(Decimal::from_integer(2)?)?;
    if !midpoint.is_positive() {
        return Err(error("book midpoint must be positive"));
    }
    let spread_bps = spread.checked_div(midpoint)?.checked_mul(Decimal::from_integer(10_000)?)?;
    let mut bid_depth = ZERO;
    for level in book.bids.iter().take(config.depth_levels) {
        bid_depth = bid_depth.checked_add(level.price.checked_mul(level.shares)?)?;
    }
    let mut ask_depth = ZERO;
    for level in book.asks.iter().take(config.depth_levels) {
        ask_depth = ask_depth.checked_add(level.price.checked_mul(level.shares)?)?;
    }
    let balanced_depth = bid_depth.min(ask_depth);
    let spread_ratio = spread.checked_div(config.target_spread)?.min(ONE);
    let spread_points = ONE
        .checked_sub(spread_ratio)?
        .max(ZERO)
        .checked_mul(Decimal::from_integer(40)?)?;
    let depth_ratio = balanced_depth
        .checked_div(config.target_depth_usd)?
        .min(ONE);
    let depth_points = depth_ratio.checked_mul(Decimal::from_integer(35)?)?;
    let age_decimal = Decimal::from_integer(age_ms as i128)?;
    let freshness_ratio = age_decimal
        .checked_div(Decimal::from_integer(config.max_staleness_ms as i128)?)?
        .min(ONE);
    let freshness_points = ONE
        .checked_sub(freshness_ratio)?
        .max(ZERO)
        .checked_mul(Decimal::from_integer(25)?)?;
    let score = spread_points
        .checked_add(depth_points)?
        .checked_add(freshness_points)?
        .rounded_hundredth();
    let quality_tier = if score >= Decimal::from_integer(75)? {
        "high_quality"
    } else if score >= Decimal::from_integer(50)? {
        "watch"
    } else {
        "low_quality"
    };

    let mut reasons = Vec::new();
    if spread <= config.target_spread.checked_div(Decimal::from_integer(4)?)? {
        reasons.push("tight_spread".to_string());
    }
    if balanced_depth >= config.target_depth_usd {
        reasons.push("two_sided_depth_present".to_string());
    } else if bid_depth == ZERO || ask_depth == ZERO {
        reasons.push("one_sided_or_empty_depth".to_string());
    } else {
        reasons.push("thin_two_sided_depth".to_string());
    }
    if age_decimal <= Decimal::from_integer(config.max_staleness_ms as i128)?
        .checked_div(Decimal::from_integer(4)?)?
    {
        reasons.push("fresh_snapshot".to_string());
    } else {
        reasons.push("aging_snapshot".to_string());
    }

    let mut criteria_failures = Vec::new();
    if spread > config.max_spread {
        criteria_failures.push("spread_above_maximum".to_string());
    }
    if balanced_depth < config.min_balanced_depth_usd {
        criteria_failures.push("two_sided_depth_below_minimum".to_string());
    }
    if age_ms > config.max_staleness_ms {
        criteria_failures.push("book_stale".to_string());
    }
    Ok(QualitySignal {
        market_id: market.market_id,
        title: market.title.clone(),
        underlying: normalize_asset_symbol(&market.underlying),
        category_slug: market.category_slug.clone(),
        quality_score: score,
        quality_tier,
        best_bid,
        best_ask,
        spread,
        spread_bps,
        bid_depth_usd: bid_depth,
        ask_depth_usd: ask_depth,
        balanced_depth_usd: balanced_depth,
        book_age_ms: age_ms,
        spread_points,
        depth_points,
        freshness_points,
        meets_quality_criteria: criteria_failures.is_empty(),
        criteria_failures,
        reasons,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn market(id: u64) -> Market {
        Market {
            market_id: id,
            title: format!("BTC sample {id}"),
            underlying: "BTC".to_string(),
            status: "OPEN".to_string(),
            active: Some(true),
            resolved: false,
            decimal_precision: 2,
            category_slug: "crypto".to_string(),
        }
    }

    fn level(price: &str, shares: &str) -> PriceLevel {
        PriceLevel {
            price: Decimal::parse(price).unwrap(),
            shares: Decimal::parse(shares).unwrap(),
        }
    }

    fn book(id: u64, bid: &str, ask: &str, timestamp_ms: i64) -> OrderBook {
        OrderBook {
            market_id: id,
            timestamp_ms,
            decimal_precision: 2,
            bids: vec![level(bid, "500"), level("0.30", "250")],
            asks: vec![level(ask, "500"), level("0.70", "250")],
        }
    }

    #[test]
    fn fixed_decimal_parses_formats_and_multiplies_exactly() {
        assert_eq!(Decimal::parse("0.500000000000000001").unwrap().to_string(), "0.500000000000000001");
        assert_eq!(Decimal::parse("-12.50").unwrap().to_string(), "-12.5");
        assert_eq!(Decimal::parse("0.40").unwrap().checked_mul(Decimal::parse("500").unwrap()).unwrap().to_string(), "200");
        assert_eq!(Decimal::parse("0.99").unwrap().checked_mul(Decimal::parse("100000000000000000000").unwrap()).unwrap().to_string(), "99000000000000000000");
        assert_eq!(Decimal::parse("0.10").unwrap().checked_div(Decimal::parse("0.01").unwrap()).unwrap().to_string(), "10");
    }

    #[test]
    fn fixed_decimal_rejects_excess_precision_and_overflow() {
        assert!(Decimal::parse("0.0000000000000000001").is_err());
        assert!(Decimal::from_integer(i128::MAX).is_err());
        assert!(Decimal::parse("1e3").is_err());
    }

    #[test]
    fn config_rejects_unbounded_scans_and_bad_thresholds() {
        let mut config = ScannerConfig::default();
        config.market_limit = 10_001;
        assert!(config.validate().is_err());
        let mut config = ScannerConfig::default();
        config.markets_per_cycle = 2;
        config.market_limit = 1;
        assert!(config.validate().is_err());
        let mut config = ScannerConfig::default();
        config.target_spread = ZERO;
        assert!(config.validate().is_err());
    }

    #[test]
    fn explicit_active_structured_market_gets_explainable_score() {
        let markets = [market(1)];
        let books = [book(1, "0.40", "0.50", 10_000)];
        let result = scan_snapshot(&markets, &books, &ScannerConfig::default(), 10_000, 0, false).unwrap();
        assert_eq!(result.signals.len(), 1);
        let signal = &result.signals[0];
        assert_eq!(signal.quality_score.to_string(), "60");
        assert_eq!(signal.spread_points.to_string(), "0");
        assert_eq!(signal.depth_points.to_string(), "35");
        assert_eq!(signal.freshness_points.to_string(), "25");
        assert!(signal.meets_quality_criteria);
        assert!(result.diagnostics.coverage_complete);
    }

    #[test]
    fn discovery_fails_closed_on_missing_or_conflicting_state() {
        let mut missing_active = market(1);
        missing_active.active = None;
        missing_active.status.clear();
        let mut closed = market(2);
        closed.status = "CLOSED".to_string();
        let mut resolved = market(3);
        resolved.resolved = true;
        let markets = [missing_active, closed, resolved];
        let result = scan_snapshot(&markets, &[], &ScannerConfig::default(), 10_000, 0, false).unwrap();
        assert!(result.signals.is_empty());
        assert_eq!(result.diagnostics.eligible_markets, 0);
    }

    #[test]
    fn stale_and_crossed_books_alert_but_never_score() {
        let markets = [market(1), market(2)];
        let books = [book(1, "0.40", "0.50", 1), book(2, "0.60", "0.50", 10_000)];
        let result = scan_snapshot(&markets, &books, &ScannerConfig::default(), 10_000, 0, false).unwrap();
        assert!(result.signals.is_empty());
        assert_eq!(result.alerts.iter().filter(|alert| alert.kind == "stale").count(), 1);
        assert_eq!(result.alerts.iter().filter(|alert| alert.kind == "crossed").count(), 1);
    }

    #[test]
    fn symbol_normalization_uses_structured_values_only_and_handles_perpetuals() {
        assert_eq!(normalize_asset_symbol("BTC/USDT:USDT"), "BTC");
        assert_eq!(normalize_asset_symbol("Binance:BTCUSDT"), "BTC");
        assert_eq!(normalize_asset_symbol("ETH_USDC"), "ETH");
    }

    #[test]
    fn cycle_rotates_and_reports_incomplete_coverage() {
        let markets: Vec<Market> = (1..=4).map(market).collect();
        let books: Vec<OrderBook> = (1..=4)
            .map(|id| book(id, "0.40", "0.50", 10_000))
            .collect();
        let mut config = ScannerConfig::default();
        config.markets_per_cycle = 2;
        let first = scan_snapshot(&markets, &books, &config, 10_000, 0, false).unwrap();
        let second = scan_snapshot(&markets, &books, &config, 10_000, first.diagnostics.next_scan_offset, false).unwrap();
        assert_eq!(first.diagnostics.scan_offset, 0);
        assert_eq!(second.diagnostics.scan_offset, 2);
        assert_eq!(first.signals.len(), 2);
        assert!(!first.diagnostics.coverage_complete);
    }

    #[test]
    fn csv_or_json_user_strings_are_json_escaped() {
        let result = ScanResult {
            diagnostics: ScanDiagnostics {
                markets_listed: 0,
                eligible_markets: 0,
                markets_selected: 0,
                markets_scanned: 0,
                markets_scored: 0,
                markets_meeting_quality_criteria: 0,
                markets_below_quality_criteria: 0,
                coverage_ratio: ONE,
                coverage_complete: true,
                scan_offset: 0,
                next_scan_offset: 0,
                universe_truncated: false,
            },
            signals: Vec::new(),
            alerts: vec![Alert { market_id: None, kind: "notice".to_string(), detail: "line\nquote\"".to_string() }],
        };
        let json = result.to_json();
        assert!(json.contains("line\\nquote\\\""));
    }
}
