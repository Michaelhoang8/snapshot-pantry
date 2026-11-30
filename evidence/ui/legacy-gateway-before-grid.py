"""Namespaced access to the preserved content-addressed snapshot engine."""

import importlib.util

from .contract import ROOT

spec = importlib.util.spec_from_file_location(
    "pantry_preserved_store", ROOT / "legacy/store.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def store(path):
    return module.Store(path)


def asset(name):
    raw = (ROOT / "legacy" / name).read_bytes()
    if name == "index.html":
        text = raw.decode("utf-8")
        text = text.replace(
            "</head>", '<link rel="stylesheet" href="/legacy-dark.css"></head>'
        )
        text = text.replace(
            "<body>",
            '<body><div class="legacy-notice">Preserved local file-snapshot exercise · <a href="/">PostgreSQL recovery workbench</a></div>',
        )
        return text.encode()
    if name == "app.js":
        return (
            raw.replace(b"'/api/", b"'/legacy/api/")
            .replace(b'"/api/', b'"/legacy/api/')
            .replace(b"`/api/", b"`/legacy/api/")
        )
    return raw
