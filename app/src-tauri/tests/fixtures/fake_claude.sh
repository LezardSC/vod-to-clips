#!/bin/sh
# Stands in for `claude` in the runner tests. FAKE_CLAUDE picks the behaviour.
# FAKE_ARGS_LOG gets one line per call: the prompt, then the resumed session if any.
# A resumed call (`-r`) prints FAKE_FIXTURE_RESUME when set; the first resumed call prints
# FAKE_FIXTURE_RESUME_ONCE instead when set.
# no_session_on_resume: resuming any session but sess-1 (the fixtures' own) fails.
# dead_once: the first resumed call fails as if its session were gone.
# fail_on_resume: every resumed call crashes.
fixture="$FAKE_FIXTURE"
resume=""
prev=""
for a in "$@"; do
  [ "$prev" = "-r" ] && resume="$a" && [ -n "$FAKE_FIXTURE_RESUME" ] && fixture="$FAKE_FIXTURE_RESUME"
  prev="$a"
done
if [ -n "$resume" ] && [ -n "$FAKE_FIXTURE_RESUME_ONCE" ] && [ ! -e "$FAKE_ARGS_LOG.once" ]; then
  : > "$FAKE_ARGS_LOG.once"
  fixture="$FAKE_FIXTURE_RESUME_ONCE"
fi
[ -n "$FAKE_ARGS_LOG" ] && { printf '%s|%s\n' "$2" "$resume"; echo "CLAUDE_FACTORY_LANG=$FACTORY_LANG"; } >> "$FAKE_ARGS_LOG"
case "$FAKE_CLAUDE" in
  no_session_on_resume)
    if [ -n "$resume" ] && [ "$resume" != "sess-1" ]; then
      echo "No conversation found with session ID: $resume" >&2
      exit 1
    fi
    cat "$fixture"
    ;;
  dead_once)
    if [ -n "$resume" ] && [ ! -e "$FAKE_ARGS_LOG.dead" ]; then
      : > "$FAKE_ARGS_LOG.dead"
      echo "No conversation found with session ID: $resume" >&2
      exit 1
    fi
    cat "$fixture"
    ;;
  fail_on_resume)
    if [ -n "$resume" ]; then
      echo "boom" >&2
      exit 3
    fi
    cat "$fixture"
    ;;
  fail)
    echo "boom" >&2
    exit 3
    ;;
  sleep)
    # A grandchild that keeps stdout open: cancel must kill the whole tree.
    sleep 60 &
    echo $! > "$FAKE_PID_FILE"
    sleep 60
    ;;
  *)
    cat "$fixture"
    ;;
esac
