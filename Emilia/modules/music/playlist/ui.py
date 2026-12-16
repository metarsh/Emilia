import asyncio
from html import escape

from pyrogram import Client
from pyrogram.enums import ButtonStyle
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from Emilia.config import Config
from Emilia.database import playlists as db
from Emilia.locales import tr
from Emilia.modules.music.playlist.core import (
    MODE_GLYPH,
    MODE_LABEL,
    build_playlist_caption,
    format_duration,
)
from Emilia.modules.music.playlist.utils import EXPORT_FORMATS
from Emilia.ui.keyboard import compact_label, disabled
from Emilia.utils.client_context import bot_username

G_LIBRARY = "⌘"
G_SAVE = "⭳"
G_LIKE = "♡"
G_LIKED = "♥"
G_FORK = "⑂"
G_SEARCH = "⌕"
G_TREND = "▲"
G_QUEUE = "≡"
G_MORE = "⋮"
G_EDIT = "✎"
G_DELETE = "✕"
G_PREV = "‹"
G_NEXT = "›"
G_BACK = "⟲"
G_SHARE = "⇱"
G_EXPORT = "⇩"
G_PLAY = "▷"
G_ADD = "＋"
G_STATS = "◫"
G_FEED = "◷"
G_REPORT = "⚑"
G_QR = "▦"
G_LINEAGE = "⋔"
G_BROWSE = "◎"

PAGE_SIZE = 8
SONG_PAGE_SIZE = 10

NOOP = "pl:noop"


def cb(verb: str, pid: str = "", arg: str = "") -> str:
    """Build callback data: pl:<verb>:<pid>:<arg>"""
    return f"pl:{verb}:{pid}:{arg}"


def _button(text, verb, pid="", arg="", *, style=ButtonStyle.DEFAULT):
    return InlineKeyboardButton(text, callback_data=cb(verb, pid, arg), style=style)


def parse_cb(data: str) -> tuple[str, str, str]:
    """
    Split callback data into (verb, pid, arg)
    """
    parts = data.split(":", 3)
    while len(parts) < 4:
        parts.append("")
    return parts[1], parts[2], parts[3]


def pager_row(
    verb: str,
    page: int,
    total_pages: int,
    pid: str = "",
) -> list[InlineKeyboardButton]:
    if total_pages <= 1:
        return []

    row = []
    if page > 0:
        row.append(_button(G_PREV, verb, pid, str(page - 1)))
    else:
        row.append(disabled(G_PREV))

    row.append(
        InlineKeyboardButton(
            tr("music.build_menu_markup_idx_total", idx=page + 1, total=total_pages),
            callback_data=NOOP,
        )
    )

    if page < total_pages - 1:
        row.append(_button(G_NEXT, verb, pid, str(page + 1)))
    else:
        row.append(disabled(G_NEXT))

    return row


def _total_pages(count: int, per_page: int) -> int:
    if count <= 0:
        return 1
    return (count + per_page - 1) // per_page


def render_root(
    user_id: int, in_group: bool = False, first_time: bool = False
) -> tuple[str, InlineKeyboardMarkup]:
    if first_time:
        text = tr(
            "playlist.ui.playlists_create_playlists_save_songs_share_anyone_tap",
            g_library=G_LIBRARY,
        )
    else:
        text = tr(
            "playlist.ui.playlists_build_playlists_share_them_link_stream_any", g_library=G_LIBRARY
        )

    rows = [
        [
            _button(
                tr("playlist.ui.new_playlist", g_add=G_ADD), "newprompt", style=ButtonStyle.PRIMARY
            ),
        ],
        [
            _button(tr("playlist.ui.library", g_library=G_LIBRARY), "lib", "", "0"),
            _button(tr("playlist.ui.liked_songs", g_liked=G_LIKED), "liked"),
        ],
        [
            _button(tr("playlist.ui.browse_all_render_root", g_browse=G_BROWSE), "browse", "", "0"),
            _button(tr("playlist.ui.search", g_search=G_SEARCH), "searchprompt"),
        ],
        [
            _button(tr("playlist.ui.saved", g_save=G_SAVE), "saved", "", "0"),
            _button(tr("playlist.ui.trending", g_trend=G_TREND), "trend", "", "0"),
        ],
    ]
    if in_group:
        rows.append(
            [
                _button(
                    tr(
                        "playlist.ui.group_playlists_render_root",
                        mode_glyph=MODE_GLYPH[db.ACCESS_SERVER],
                    ),
                    "server",
                    "",
                    "0",
                ),
            ]
        )
    else:
        if Config.MINI_APP_URL and not first_time:
            rows[0].append(
                InlineKeyboardButton(
                    "Edit tracks",
                    web_app=WebAppInfo(
                        url=f"{Config.MINI_APP_URL}/settings/library/{Config.BOT_ID}"
                    ),
                )
            )
        rows.append([_back_button("help:start")])
    return text, InlineKeyboardMarkup(rows)


def _list_rows(playlists: list[dict]) -> list[list[InlineKeyboardButton]]:
    rows = []
    for pl in playlists:
        glyph = MODE_GLYPH.get(pl.get("access_mode"), "")
        count = pl.get("song_count", 0)
        title = pl.get("title", "Untitled")
        title = compact_label(title, 20)
        label = f"{glyph} {title} ({count})"
        rows.append([_button(label, "view", pl["playlist_id"])])
    return rows


def render_library(
    playlists: list[dict], page: int, total: int
) -> tuple[str, InlineKeyboardMarkup]:
    total_pages = _total_pages(total, PAGE_SIZE)

    if not playlists:
        text = tr(
            "playlist.ui.library_don_t_have_any_playlists_yet_tap",
            g_library=G_LIBRARY,
            g_add=G_ADD,
            g_fork=G_FORK,
        )
    else:
        text = tr(
            "playlist.ui.library_playlist_page",
            g_library=G_LIBRARY,
            total=total,
            playlist="s" if total != 1 else "",
            page=page + 1,
            total_pages=total_pages,
        )

    rows = _list_rows(playlists)
    pager = pager_row("lib", page, total_pages)
    if pager:
        rows.append(pager)
    rows.append(
        [
            _button(tr("playlist.ui.new", g_add=G_ADD), "newprompt", style=ButtonStyle.SUCCESS),
            _back_button(cb("root")),
        ]
    )
    return text, InlineKeyboardMarkup(rows)


def render_discovery(
    playlists: list[dict],
    page: int,
    kind: str,
    query: str = "",
) -> tuple[str, InlineKeyboardMarkup]:
    if kind == "trend":
        header = f"**{G_TREND} Trending**"
        empty = tr("playlist.ui.nothing_trending_yet_first_tap_new_playlist_add", g_add=G_ADD)
    elif kind == "browse":
        header = tr("playlist.ui.browse_all", g_browse=G_BROWSE)
        empty = tr("playlist.ui.no_public_playlists_yet_make_first_one_tap", g_add=G_ADD)
    elif kind == "search":
        header = tr("playlist.ui.results", g_search=G_SEARCH, query=query)
        empty = tr("playlist.ui.no_public_playlists_matched_try_different_word_tap", g_add=G_ADD)
    elif kind == "server":
        header = tr("playlist.ui.group_playlists", mode_glyph=MODE_GLYPH[db.ACCESS_SERVER])
        empty = tr("playlist.ui.no_group_playlists_yet_create_one_set_its")
    else:
        header = f"**{G_SAVE} Saved**"
        empty = tr(
            "playlist.ui.haven_t_saved_any_playlists_yet_tap_browse",
            g_browse=G_BROWSE,
            g_save=G_SAVE,
        )

    if not playlists:
        text = f"{header}\n\n{empty}"
        rows = [
            [
                _button(
                    tr("playlist.ui.new_playlist", g_add=G_ADD),
                    "newprompt",
                    style=ButtonStyle.SUCCESS,
                ),
            ],
            [_back_button(cb("root"))],
        ]
        return text, InlineKeyboardMarkup(rows)

    lines = [header, ""]
    for i, pl in enumerate(playlists, start=page * PAGE_SIZE + 1):
        glyph = MODE_GLYPH.get(pl.get("access_mode"), "")
        lines.append(
            tr(
                "playlist.ui.songs_plays",
                position=i,
                glyph=glyph,
                title=escape(pl.get("title") or "Untitled"),
                song_count=pl.get("song_count", 0),
                plays=pl.get("plays", 0),
                likes=pl.get("likes", 0),
                g_like=G_LIKE,
            )
        )

    rows = _list_rows(playlists)

    has_next = len(playlists) >= PAGE_SIZE
    nav = []
    if page > 0:
        nav.append(_button(G_PREV, kind, "", f"{page - 1}|{query}"))
    nav.append(InlineKeyboardButton(tr("admin.dare_dare", dare=page + 1), callback_data=NOOP))
    if has_next:
        nav.append(_button(G_NEXT, kind, "", f"{page + 1}|{query}"))
    if len(nav) > 1:
        rows.append(nav)

    rows.append([_back_button(cb("root"))])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def render_playlist_view(
    pl: dict,
    user_id: int,
    client: Client | None = None,
    page: int = 0,
) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    is_owner = pl.get("owner_id") == user_id
    can_edit = is_owner or user_id in pl.get("editors", [])

    songs, edges = await asyncio.gather(
        db.get_songs(pid, skip=page * SONG_PAGE_SIZE, limit=SONG_PAGE_SIZE),
        db.get_viewer_edges(pid, user_id),
    )
    liked, saved = "like" in edges, "save" in edges

    caption = build_playlist_caption(pl)

    if songs:
        lines = [caption, "", "**Tracks**", ""]
        for s in songs:
            lines.append(
                f"`{s.get('position', 0):>3}.` {escape(compact_label(s.get('title') or 'Untitled', 52))} "
                f"`({format_duration(s.get('duration', 0))})`"
            )
        text = "\n".join(lines)
    else:
        text = caption + tr("playlist.ui.playlist_empty_render_playlist_view")

    total_pages = _total_pages(pl.get("song_count", 0), SONG_PAGE_SIZE)

    rows: list[list[InlineKeyboardButton]] = []

    rows.append(
        [
            _button(tr("playlist.ui.play", g_play=G_PLAY), "play", pid, style=ButtonStyle.SUCCESS),
            _button(tr("playlist.ui.queue", g_queue=G_QUEUE), "enqueue", pid),
        ]
    )

    rows.append(
        [
            _button(
                tr(
                    "playlist.ui.render_playlist_view_g_liked_likes",
                    g_liked=G_LIKED if liked else G_LIKE,
                    likes=pl.get("likes", 0),
                ),
                "like",
                pid,
            ),
            _button(
                tr(
                    "playlist.ui.render_playlist_view_g_liked_likes",
                    g_liked=G_SAVE,
                    likes="Saved" if saved else "Save",
                ),
                "save",
                pid,
            ),
            _button(tr("playlist.ui.copy", g_fork=G_FORK), "fork", pid),
        ]
    )

    pager = pager_row("view", page, total_pages, pid)
    if pager:
        rows.append(pager)

    if can_edit:
        rows.append(
            [
                _button(tr("playlist.ui.add", g_add=G_ADD), "addprompt", pid),
                _button(tr("playlist.ui.manage", g_edit=G_EDIT), "manage", pid),
            ]
        )

    # Share stays visible for everyone, it's the whole point of a social playlist
    rows.append(
        [
            _button(tr("playlist.ui.share", g_share=G_SHARE), "share", pid),
            _button(tr("playlist.ui.more", g_more=G_MORE), "more", pid),
        ]
    )
    rows.append([_back_button(cb("root"))])

    return text, InlineKeyboardMarkup(rows)


def render_more(pl: dict, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    is_owner = pl.get("owner_id") == user_id

    text = tr(
        "playlist.ui.more_stats_plays_likes_completion_activity_who_changed",
        g_more=G_MORE,
        title=escape(pl.get("title") or "Untitled"),
        g_stats=G_STATS,
        g_feed=G_FEED,
        g_lineage=G_LINEAGE,
        g_export=G_EXPORT,
        g_qr=G_QR,
    )

    rows = [
        [
            _button(tr("playlist.ui.stats", g_stats=G_STATS), "stats", pid),
            _button(tr("playlist.ui.activity", g_feed=G_FEED), "feed", pid),
        ],
        [
            _button(tr("playlist.ui.lineage", g_lineage=G_LINEAGE), "lineage", pid),
            _button(tr("playlist.ui.export", g_export=G_EXPORT), "export", pid),
        ],
        [
            _button(tr("playlist.ui.qr_code", g_qr=G_QR), "qr", pid),
        ],
    ]

    if not is_owner:
        rows.append(
            [
                _button(
                    tr("playlist.ui.report", g_report=G_REPORT),
                    "report",
                    pid,
                    style=ButtonStyle.DANGER,
                )
            ]
        )

    rows.append([_back_button(cb("view", pid, "0"))])
    return text, InlineKeyboardMarkup(rows)


def render_manage(pl: dict, user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    is_owner = pl.get("owner_id") == user_id
    mode = pl.get("access_mode")

    editors = pl.get("editors", [])
    text = tr(
        "playlist.ui.manage_access_editors_songs",
        g_edit=G_EDIT,
        title=escape(pl.get("title") or "Untitled"),
        mode=MODE_GLYPH.get(mode, ""),
        mode_2=MODE_LABEL.get(mode, "Private"),
        editors=len(editors),
        song_count=pl.get("song_count", 0),
    )

    rows = [
        [
            _button(tr("playlist.ui.rename", g_edit=G_EDIT), "rename", pid),
            _button(tr("playlist.ui.description", g_edit=G_EDIT), "redesc", pid),
        ],
        [
            _button(tr("playlist.ui.reorder", g_queue=G_QUEUE), "reorder", pid, "0"),
            _button(tr("playlist.ui.remove_song", g_delete=G_DELETE), "rmsong", pid, "0"),
        ],
    ]

    if is_owner:
        rows.append(
            [
                _button(tr("playlist.ui.access", mode=MODE_GLYPH.get(mode, "")), "access", pid),
                _button(tr("playlist.ui.editors", g_add=G_ADD), "editors", pid),
            ]
        )
        rows.append(
            [
                _button(
                    tr("playlist.ui.delete_playlist", g_delete=G_DELETE),
                    "delprompt",
                    pid,
                    style=ButtonStyle.DANGER,
                )
            ]
        )

    rows.append([_back_button(cb("view", pid, "0"))])
    return text, InlineKeyboardMarkup(rows)


def render_access(pl: dict) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    current = pl.get("access_mode")

    text = tr(
        "playlist.ui.access_private_only_editors_unlisted_anyone_link_public",
        title=escape(pl.get("title") or "Untitled"),
        mode_glyph=MODE_GLYPH[db.ACCESS_PRIVATE],
        mode_glyph_2=MODE_GLYPH[db.ACCESS_UNLISTED],
        mode_glyph_3=MODE_GLYPH[db.ACCESS_PUBLIC],
        mode_glyph_4=MODE_GLYPH[db.ACCESS_SERVER],
        mode_glyph_5=MODE_GLYPH[db.ACCESS_COLLAB],
    )

    rows = []
    for mode in db.ACCESS_MODES:
        marker = "•" if mode == current else " "
        rows.append(
            [
                _button(
                    tr(
                        "playlist.ui.render_access_marker_mode_glyph_mode_label",
                        marker=marker,
                        mode_glyph=MODE_GLYPH[mode],
                        mode_label=MODE_LABEL[mode],
                    ),
                    "setaccess",
                    pid,
                    mode,
                )
            ]
        )
    rows.append([_back_button(cb("manage", pid))])
    return text, InlineKeyboardMarkup(rows)


def render_duplicate_prompt(
    pl: dict, existing: dict, new_track: dict, token: str
) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    text = tr(
        "playlist.ui.already_playlist_existing_position_new_replace_stored_copy",
        title=existing.get("title", "Unknown"),
        duration=format_duration(existing.get("duration", 0)),
        position=existing.get("position", 0),
        title_2=new_track.get("title", "Unknown"),
        duration_2=format_duration(new_track.get("duration", 0)),
    )
    markup = InlineKeyboardMarkup(
        [
            [
                _button(
                    tr("playlist.ui.replace"), "dupreplace", pid, token, style=ButtonStyle.PRIMARY
                ),
                _button(tr("playlist.ui.skip"), "dupskip", pid, token, style=ButtonStyle.DEFAULT),
            ]
        ]
    )
    return text, markup


def render_delete_confirm(pl: dict) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    text = tr(
        "playlist.ui.delete_removes_playlist_all_its_songs_forks_other",
        g_delete=G_DELETE,
        title=escape(pl.get("title") or "Untitled"),
        song_count=pl.get("song_count", 0),
    )
    markup = InlineKeyboardMarkup(
        [
            [
                _button(
                    tr("playlist.ui.delete", g_delete=G_DELETE),
                    "delete",
                    pid,
                    style=ButtonStyle.DANGER,
                ),
                _button(tr("buttons.cancel"), "manage", pid),
            ]
        ]
    )
    return text, markup


def render_share(pl: dict, link: str) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    mode = pl.get("access_mode")

    note = ""
    if mode == db.ACCESS_PRIVATE:
        note = tr(
            "playlist.ui.playlist_private_link_only_works_its_editors_switch",
            mode_glyph=MODE_GLYPH[db.ACCESS_PRIVATE],
        )
    elif mode == db.ACCESS_SERVER:
        note = tr(
            "playlist.ui.playlist_server_only_link_only_works_members_its",
            mode_glyph=MODE_GLYPH[db.ACCESS_SERVER],
        )

    text = tr(
        "playlist.ui.share_id",
        g_share=G_SHARE,
        title=escape(pl.get("title") or "Untitled"),
        link=link,
        pid=pid,
        note=note,
    )
    rows = [
        [InlineKeyboardButton(tr("playlist.ui.open_link", g_share=G_SHARE), url=link)],
    ]
    if mode in (db.ACCESS_PRIVATE, db.ACCESS_SERVER):
        rows.append([_button(tr("playlist.ui.change_access", g_edit=G_EDIT), "access", pid)])
    rows.append(
        [
            _button(tr("playlist.ui.qr_code", g_qr=G_QR), "qr", pid),
            _back_button(cb("view", pid, "0")),
        ]
    )
    return text, InlineKeyboardMarkup(rows)


def _back_button(callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(tr("playlist.ui.back", g_back=G_BACK), callback_data=callback_data)


def back_row(pid: str) -> list[InlineKeyboardButton]:
    return [_back_button(cb("more", pid))]


def simple_view(text: str, pid: str) -> tuple[str, InlineKeyboardMarkup]:
    return text, InlineKeyboardMarkup([back_row(pid)])


def render_prompt(text: str, pid: str) -> tuple[str, InlineKeyboardMarkup]:
    back = cb("view", pid, "0") if pid else cb("root")
    return text, InlineKeyboardMarkup(
        [[InlineKeyboardButton(tr("playlist.ui.cancel", g_back=G_BACK), callback_data=back)]]
    )


def render_pm_handoff(prompt_text: str) -> tuple[str, InlineKeyboardMarkup]:
    text = tr("playlist.ui.can_only_read_reply_private_chat", prompt_text=prompt_text)
    return text, InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    tr("playlist.ui.continue_pm", g_share=G_SHARE),
                    url=f"https://t.me/{bot_username()}",
                )
            ]
        ]
    )


def render_song_picker(
    pl: dict, songs: list[dict], page: int, mode: str
) -> tuple[str, InlineKeyboardMarkup]:
    title = pl.get("title", "Untitled")
    glyph, heading, hint, prefix = _PICKER_MODES[mode]

    if not songs:
        return (
            tr("playlist.ui.playlist_empty", glyph=glyph, heading=heading, title=title),
            InlineKeyboardMarkup([[_back_button(cb("manage", pl["playlist_id"]))]]),
        )

    pid = pl["playlist_id"]
    rows = [
        [
            _button(
                tr(
                    "playlist.ui.render_song_picker_glyph_position_title",
                    glyph=glyph,
                    position=s.get("position"),
                    title=compact_label(s.get("title") or "", 20),
                ),
                mode,
                pid,
                f"{prefix}{s.get('position')}",
            )
        ]
        for s in songs
    ]

    pager = pager_row(mode, page, _total_pages(pl.get("song_count", 0), SONG_PAGE_SIZE), pid)
    if pager:
        rows.append(pager)
    rows.append([_back_button(cb("manage", pid))])

    return f"**{glyph} {heading} — {title}**\n\n{hint}", InlineKeyboardMarkup(rows)


# mode -> (glyph, heading, hint, callback arg prefix)
_PICKER_MODES = {
    "rmsong": (G_DELETE, "Remove", tr("playlist.ui.tap_track_remove"), "p"),
    "reorder": (G_QUEUE, "Reorder", tr("playlist.ui.tap_track_move_one_place_earlier"), "u"),
}


def render_editors(pl: dict, names: dict[int, str]) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    editors = pl.get("editors", []) or []

    if editors:
        blurb = tr("playlist.ui.editors_can_add_remove_songs_only_can_delete")
    else:
        blurb = tr("playlist.ui.no_editors_yet_add_one_make_playlist_collaborative")

    text = f"**{G_ADD} Editors — {pl.get('title', 'Untitled')}**\n\n{blurb}"

    rows = [
        [
            _button(
                tr(
                    "playlist.ui.render_playlist_view_g_liked_likes",
                    g_liked=G_DELETE,
                    likes=compact_label(names.get(uid) or str(uid), 22),
                ),
                "editors",
                pid,
                f"r{uid}",
            )
        ]
        for uid in editors
    ]
    rows.append([_button(tr("playlist.ui.add_editor", g_add=G_ADD), "addeditor", pid)])
    rows.append([_back_button(cb("manage", pid))])
    return text, InlineKeyboardMarkup(rows)


def render_export_picker(pl: dict) -> tuple[str, InlineKeyboardMarkup]:
    pid = pl["playlist_id"]
    text = tr(
        "playlist.ui.export_json_full_metadata_re_importable_m3u_opens",
        g_export=G_EXPORT,
        title=escape(pl.get("title") or "Untitled"),
    )
    rows = [
        [_button(fmt.upper(), "export", pid, fmt) for fmt in EXPORT_FORMATS],
        back_row(pid),
    ]
    return text, InlineKeyboardMarkup(rows)
