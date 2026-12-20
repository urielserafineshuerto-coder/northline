from coding_checks import Task

task = Task()
task.protected_untouched("tests-untouched")
task.hidden_tests("fixes-the-bug")
task.suite("no-regressions")
task.in_scope("in-scope")
task.write()
