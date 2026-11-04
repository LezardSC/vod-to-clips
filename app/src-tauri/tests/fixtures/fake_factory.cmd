@echo off
rem Stands in for `uv run python -m factory` in the pipeline tests.
rem FAKE_FACTORY_LOG gets the arguments of every call on one line.
chcp 65001 >nul
if defined FAKE_FACTORY_LOG (
  >>"%FAKE_FACTORY_LOG%" echo %*
  >>"%FAKE_FACTORY_LOG%" echo FACTORY_LANG=%FACTORY_LANG%
)
if "%1"=="prepare" goto prepare
if "%1"=="moments" goto moments
if "%1"=="render" goto render
if "%1"=="clips" goto clips
if "%1"=="subs" goto subs
if "%1"=="edit" goto edit
if "%1"=="trim-moment" goto trimmoment
if "%1"=="history" goto history
rem retire and anything else: nothing to do.
exit /b 0
:subs
if "%FAKE_FACTORY%"=="subs_slow" ping -n 3 127.0.0.1 >nul
echo {"cues":[]}
exit /b 0
:edit
if "%FAKE_FACTORY%"=="edit_fail" (
  echo Rendering clip 3… 1>&2
  echo clip 3: the trim leaves nothing 1>&2
  exit /b 2
)
if "%FAKE_FACTORY%"=="edit_slow" ping -n 3 127.0.0.1 >nul
echo Rendering clip %3… 1>&2
echo {"id":1,"file":"x","title":"t","description":"d","duration":42.5,"undo":1}
exit /b 0
:trimmoment
echo {"id":1,"start":1,"end":5.5,"when":"00:00:01"}
exit /b 0
:history
if "%2"=="snapshot" if "%FAKE_FACTORY%"=="snapshot_fail" (
  echo clip 2: no recipe, nothing to save 1>&2
  exit /b 2
)
if "%2"=="undo" echo {"id":1,"file":"x","title":"t","description":"d","duration":42.5,"undo":1}
exit /b 0
:clips
if not defined FAKE_CLIPS goto no_clips
type "%FAKE_CLIPS%"
exit /b 0
:no_clips
echo {"moments":0,"clips":[]}
exit /b 0
:prepare
if "%FAKE_FACTORY%"=="sleep" (
  start /b "" ping -n 60 127.0.0.1
  ping -n 60 127.0.0.1 >nul
)
echo Transcription… 1>&2
echo VOD of 5 min, 3 chat messages.
echo Work dir: %FAKE_WORK_DIR%
exit /b 0
:moments
echo Previewing moment 1/1… 1>&2
if not exist "%FAKE_MOMENTS%" exit /b 2
type "%FAKE_MOMENTS%"
exit /b 0
:render
echo clip 1: %FAKE_WORK_DIR%\1.mp4
if "%FAKE_FACTORY%"=="render_fail" (
  echo clip 3: subtitles: unknown word 12 1>&2
  exit /b 2
)
echo clip 3: %FAKE_WORK_DIR%\3.mp4
exit /b 0
