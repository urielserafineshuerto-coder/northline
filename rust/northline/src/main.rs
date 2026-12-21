use northline_rs::{scan_snapshot, Decimal, Market, OrderBook, PriceLevel, ScannerConfig};
use std::process::ExitCode;

fn decimal(value: &str) -> Decimal {
    Decimal::parse(value).expect("demo fixture decimal is valid")
}

fn market(market_id: u64, title: &str, underlying: &str) -> Market {
    Market {
        market_id,
        title: title.to_string(),
        underlying: underlying.to_string(),
        status: "OPEN".to_string(),
        active: Some(true),
        resolved: false,
        decimal_precision: 3,
        category_slug: "crypto".to_string(),
    }
}

fn book(
    market_id: u64,
    bid: &str,
    ask: &str,
    shares: &str,
    timestamp_ms: i64,
) -> OrderBook {
    OrderBook {
        market_id,
        timestamp_ms,
        decimal_precision: 3,
        bids: vec![PriceLevel {
            price: decimal(bid),
            shares: decimal(shares),
        }],
        asks: vec![PriceLevel {
            price: decimal(ask),
            shares: decimal(shares),
        }],
    }
}

fn run_demo() -> Result<(), String> {
    let now_ms = 1_700_000_000_000_i64;
    let markets = vec![
        market(1, "BNB sample market", "BNB"),
        market(2, "BTC sample market", "BTC/USDT:USDT"),
        market(3, "ETH stale-book example", "ETH"),
        market(4, "SOL crossed-book example", "SOL"),
    ];
    let books = vec![
        book(1, "0.390", "0.400", "500", now_ms),
        book(2, "0.470", "0.490", "900", now_ms),
        book(3, "0.580", "0.610", "220", now_ms - 10_000),
        book(4, "0.600", "0.550", "100", now_ms),
    ];
    let result = scan_snapshot(
        &markets,
        &books,
        &ScannerConfig::default(),
        now_ms,
        0,
        false,
    )
    .map_err(|problem| problem.to_string())?;
    println!("{}", result.to_json());
    Ok(())
}

fn usage() {
    println!(
        "Northline Rust scanner (offline/read-only)\n\nUsage:\n  cargo run -p northline-rs -- demo\n\nThe demo uses deterministic in-memory data. This binary has no network, signing, or order APIs."
    );
}

fn main() -> ExitCode {
    let command = std::env::args().nth(1).unwrap_or_else(|| "demo".to_string());
    match command.as_str() {
        "demo" => match run_demo() {
            Ok(()) => ExitCode::SUCCESS,
            Err(problem) => {
                eprintln!("northline-rs: {problem}");
                ExitCode::FAILURE
            }
        },
        "help" | "--help" | "-h" => {
            usage();
            ExitCode::SUCCESS
        }
        other => {
            eprintln!("Unknown command: {other}");
            usage();
            ExitCode::from(2)
        }
    }
}
