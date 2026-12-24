"""The built-in commentary display plugin. No worker or per-slot writes.

PluginSettings owns the six switches, card count and roster name preference.
Publish them separately from the lineup so a reorder or DB fill cannot
reset them and unmuting needs no backup of the casters.
"""
import threading

from . import CommentaryModel
from .PluginTypes import (HOST_PLATFORM, Field, FieldType, Manifest, Option,
                          Permissions)

PLUGIN_ID = "taguyan.commentary"

CARD_COUNT = Field(
    key="card_count", type=FieldType.SELECT, required=True,
    default=str(len(CommentaryModel.SLOTS)),
    label={"ja": "一覧に表示する人数", "en": "Casters in the panel"},
    options=tuple(Option(str(n), {"ja": f"{n}名", "en": str(n)})
                  for n in range(4, len(CommentaryModel.SLOTS) + 1)),
    help={"ja": "人数を減らしても入力内容と「配信に表示」の設定は残ります。",
          "en": "Reducing the count keeps all entries and their on-stream settings."})

NAME_STYLE = Field(
    key="name_style", type=FieldType.SELECT, required=True, default="profile",
    label={"ja": "名簿の名前表記", "en": "Roster names"},
    options=(
        Option("profile", {"ja": "名簿の指定に従う", "en": "Use each profile’s preference"}),
        Option("en", {"ja": "英字優先", "en": "Prefer Latin letters"}),
        Option("ja", {"ja": "日本語優先", "en": "Prefer Japanese"}),
        Option("single", {"ja": "名前を1つだけ登録", "en": "Single name"}),
    ),
    help={"ja": "名簿で日本語名と英字名を別々に登録できます。優先表記は次に候補を選ぶときに使います。"
                "「名前を1つだけ登録」に戻しても、もう一方の表記は残ります。",
          "en": "Save Japanese and Latin spellings separately. The preference applies to new picks. "
                "Single name keeps the other spelling on file."})

MANIFEST = Manifest(
    manifest=1, id=PLUGIN_ID, version="1.0.1",
    name={"ja": "実況・解説の表示設定", "en": "Commentary display"},
    description={
        "ja": "実況・解説者の日本語名と英字名を名簿に登録し、呼び出す表記と一覧の人数を選べます。"
              "チェックした項目を全員のカードと配信画面に表示します。チェックを外しても入力内容は残ります。",
        "en": "Choose the card count and how to display names from the roster. "
              "Checked fields appear on all caster cards and on stream. Unchecking a field keeps its value.",
    },
    author="taguyan", license="see LICENSE", min_autona="",
    protocol=(1,), platforms=(HOST_PLATFORM,), entry=(), jobs=(),
    permissions=Permissions(network=(), files="inputs", spawn=False,
                            autona_api="none"),
    # The stored switches are mute flags. Both UIs show their inverse.
    settings=(CARD_COUNT, NAME_STYLE) + tuple(
        Field(key=key, type=FieldType.BOOL, default=False,
              label={"ja": ja, "en": en})
        for key, ja, en in (
            ("name", "名前", "Name"),
            ("team", "チーム / 所属", "Team / affiliation"),
            ("role", "役割", "Role"),
            ("icon", "アイコン", "Icon"),
            ("note", "コメント", "Comment"),
            ("twitter", "Twitter", "Twitter"),
        )
    ))

_lock = threading.Lock()


def Refresh(settings):
    """At launch and after a successful settings PATCH. Read the latest
    config under one lock so concurrent PATCHes cannot publish in reverse."""
    from . import StateSchema as schema
    from .StateManager import StateManager

    with _lock:
        values = settings.Get(PLUGIN_ID, MANIFEST, dev=False)
        StateManager.SetIfChanged(schema.COMMENTARY_DISPLAY_ROOT, {
            "cardCount": int(values[CARD_COUNT.key]),
            "nameStyle": values[NAME_STYLE.key],
            "muted": {field.key: values[field.key] for field in MANIFEST.settings
                      if field.type == FieldType.BOOL},
        })
