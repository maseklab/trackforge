"""python -m trackforge_web            the server
python -m trackforge_web --selftest   loads everything and ends; for the check of an image before it is used"""
import sys

from . import config


def selftest():
    from trackforge_core import toolset
    from trackforge_core.ocr.net import Net

    from . import app, texts
    assert texts.tr("log_start", "x") != "log_start" and app.app.routes and len(Net().alphabet) > 200
    st = toolset.status(None)
    print("TF-SELFTEST-OK", config.VERSION, st.state)
    return 0


def main():
    if "--selftest" in sys.argv:
        return selftest()
    import uvicorn

    from .app import app
    uvicorn.run(app, host="0.0.0.0", port=config.PORT, log_level="warning", timeout_graceful_shutdown=2, server_header=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
