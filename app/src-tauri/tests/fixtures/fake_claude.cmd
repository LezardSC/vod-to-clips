@echo off
rem Stands in for `claude` in the runner tests. FAKE_CLAUDE picks the behaviour.
rem FAKE_ARGS_LOG gets one line per call: the prompt, then the resumed session if any,
rem written by FAKE_ARGV_LOGGER (examples/argv_log.rs) from %* as npm's shim passes it to node.
rem A resumed call (`-r`) prints FAKE_FIXTURE_RESUME when set; the first resumed call prints
rem FAKE_FIXTURE_RESUME_ONCE instead when set.
rem no_session_on_resume: resuming any session but sess-1 (the fixtures' own) fails.
rem dead_once: the first resumed call fails as if its session were gone.
rem fail_on_resume: every resumed call crashes.
chcp 65001 >nul
setlocal
set "fixture=%FAKE_FIXTURE%"
set "resume="
:args
if "%~1"=="" goto done_args
if "%~1"=="-r" (
  set "resume=%~2"
  if defined FAKE_FIXTURE_RESUME set "fixture=%FAKE_FIXTURE_RESUME%"
)
shift
goto args
:done_args
if defined resume if defined FAKE_FIXTURE_RESUME_ONCE if not exist "%FAKE_ARGS_LOG%.once" (
  type nul > "%FAKE_ARGS_LOG%.once"
  set "fixture=%FAKE_FIXTURE_RESUME_ONCE%"
)
if defined FAKE_ARGS_LOG "%FAKE_ARGV_LOGGER%" %*
if "%FAKE_CLAUDE%"=="no_session_on_resume" if defined resume if not "%resume%"=="sess-1" (
  echo No conversation found with session ID: %resume% 1>&2
  exit /b 1
)
if "%FAKE_CLAUDE%"=="dead_once" if defined resume if not exist "%FAKE_ARGS_LOG%.dead" (
  type nul > "%FAKE_ARGS_LOG%.dead"
  echo No conversation found with session ID: %resume% 1>&2
  exit /b 1
)
if "%FAKE_CLAUDE%"=="fail_on_resume" if defined resume (
  echo boom 1>&2
  exit /b 3
)
if "%FAKE_CLAUDE%"=="fail" (
  echo boom 1>&2
  exit /b 3
)
if "%FAKE_CLAUDE%"=="sleep" (
  rem A grandchild that keeps stdout open: cancel must kill the whole tree.
  start /b "" ping -n 60 127.0.0.1
  ping -n 60 127.0.0.1 >nul
  exit /b 0
)
type "%fixture%"
