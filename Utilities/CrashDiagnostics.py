"""Keep Python thread stacks when a native Qt/driver extension crashes."""
import faulthandler
from datetime import datetime, timezone

_crash_stream = None


def install_crash_diagnostics():
    global _crash_stream
    if _crash_stream is None:
        from Utilities.AppPaths import get_default_logs_dir
        try:
            stream = (get_default_logs_dir() / 'native-crash.log').open('a', encoding='utf-8')
            stream.write(f'\nNative crash diagnostics enabled: {datetime.now(timezone.utc).isoformat()}\n')
            stream.flush()
            faulthandler.enable(file=stream, all_threads=True)
        except (OSError, RuntimeError):
            if 'stream' in locals():
                stream.close()
            return
        _crash_stream = stream  # faulthandler needs this descriptor to stay open.
