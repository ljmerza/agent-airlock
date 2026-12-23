#!/bin/sh
# The second (since the epoch) at which root ends this container whatever happens inside: ISO_HARD, or later when the owner's
# command gave it more time (/iso-in/end, on a mount that is read-only in here), but never past ISO_MOST. Anything
# else in that file, or none, changes nothing. Asked by entry.sh's timer and by Docker's health check, both as root.
hard="$ISO_HARD"
end="$(head -c 11 /iso-in/end 2>/dev/null)"
case "$end" in
  '' | *[!0-9]*) ;;
  *)
    later=$((end + ISO_GRACE))
    [ "$later" -gt "$ISO_MOST" ] && later="$ISO_MOST"
    [ "$later" -gt "$hard" ] && hard="$later"
    ;;
esac
echo "$hard"
