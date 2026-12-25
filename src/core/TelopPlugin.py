"""The built-in telop plugin: how the plugins page lists the telop.

Like the archive clipper it has a page of its own (the telop page), and like
the commentary display it has no worker, jobs or folder: TelopService and
TelopComments do the work inside Autona. A manifest only; its settings are
on its page (user_data/telops.json).
"""
from .PluginTypes import HOST_PLATFORM, Manifest, Permissions

PLUGIN_ID = "taguyan.telop"

MANIFEST = Manifest(
    manifest=1, id=PLUGIN_ID, version="1.0.0",
    name={"ja": "テロップ", "en": "Telop"},
    description={
        "ja": "用意した文言やその場で入力した文言を配信画面に出します。"
              "YouTube ライブのコメントを一覧から選んで出すこともできます。",
        "en": "Shows prepared or typed texts on stream. "
              "Comments of a YouTube live stream can be picked from a list and shown too.",
    },
    author="taguyan", license="see LICENSE", min_autona="",
    protocol=(1,), platforms=(HOST_PLATFORM,), entry=(), jobs=(),
    # The YouTube Data API (TelopComments.API), only while comments are read.
    permissions=Permissions(network=("www.googleapis.com",), files="data",
                            spawn=False, autona_api="none",
                            note={
        "ja": "YouTube に接続するのは、コメントを取得している間だけです。"
              "文言と設定は、この PC の Autona の user_data に保存します。",
        "en": "YouTube is contacted only while comments are being read. "
              "Texts and settings are saved in Autona's user_data on this PC.",
    }),
    settings=())
