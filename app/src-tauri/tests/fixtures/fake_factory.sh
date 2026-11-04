#!/bin/sh
# Stands in for `uv run python -m factory` in the pipeline tests.
# FAKE_FACTORY_LOG gets every argument of every call, one per line, then an `--` line.
[ -n "$FAKE_FACTORY_LOG" ] && { printf '%s\n' "$@"; echo "FACTORY_LANG=$FACTORY_LANG"; echo "--"; } >> "$FAKE_FACTORY_LOG"
case "$1" in
  prepare)
    if [ "$FAKE_FACTORY" = "sleep" ]; then
      sleep 60 &
      echo $! > "$FAKE_PID_FILE"
      sleep 60
    fi
    echo "Transcription…" >&2
    echo "VOD of 5 min, 3 chat messages."
    echo "Work dir: $FAKE_WORK_DIR"
    ;;
  moments)
    echo "Previewing moment 1/1…" >&2
    cat "$FAKE_MOMENTS" || exit 2
    ;;
  clips)
    if [ -n "$FAKE_CLIPS" ]; then
      cat "$FAKE_CLIPS"
    else
      echo '{"moments":0,"clips":[]}'
    fi
    ;;
  retire)
    exit 0
    ;;
  subs)
    [ "$FAKE_FACTORY" = "subs_slow" ] && sleep 2
    echo '{"cues":[]}'
    ;;
  edit)
    case "$FAKE_FACTORY" in
      edit_fail)
        echo "Rendering clip 3…" >&2
        echo "clip 3: the trim leaves nothing" >&2
        exit 2
        ;;
      edit_slow) sleep 2 ;;
    esac
    echo "Rendering clip $3…" >&2
    echo '{"id":1,"file":"x","title":"t","description":"d","duration":42.5,"undo":1}'
    ;;
  trim-moment)
    echo '{"id":1,"start":1,"end":5.5,"when":"00:00:01"}'
    ;;
  history)
    if [ "$2" = "snapshot" ] && [ "$FAKE_FACTORY" = "snapshot_fail" ]; then
      echo "clip 2: no recipe, nothing to save" >&2
      exit 2
    fi
    [ "$2" = "undo" ] && echo '{"id":1,"file":"x","title":"t","description":"d","duration":42.5,"undo":1}'
    exit 0
    ;;
  render)
    if [ "$FAKE_FACTORY" = "render_fail" ]; then
      echo "clip 1: $FAKE_WORK_DIR/1.mp4"
      echo "clip 3: subtitles: unknown word 12" >&2
      exit 2
    fi
    echo "clip 1: $FAKE_WORK_DIR/1.mp4"
    echo "clip 3: $FAKE_WORK_DIR/3.mp4"
    ;;
esac
