from dataclasses import dataclass, field

from pyrogram import enums, types


@dataclass
class Content:
    texts: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    kinds: set[str] = field(default_factory=set)
    emoji: list[int] = field(default_factory=list)
    filenames: list[str] = field(default_factory=list)

    def formatted(self, value, entities=None):
        if not value:
            return
        if isinstance(value, types.FormattedText):
            entities = value.entities
            value = value.text
        if value:
            self.texts.append(value)
        for entity in entities or ():
            if entity.type == enums.MessageEntityType.TEXT_LINK and entity.url:
                self.links.append(entity.url)
            if entity.type == enums.MessageEntityType.CUSTOM_EMOJI and entity.custom_emoji_id:
                if str(entity.custom_emoji_id).isdecimal():
                    self.emoji.append(int(entity.custom_emoji_id))
            if entity.type:
                self.kinds.add(entity.type.name.lower())

    def media(self, item):
        if not item:
            return
        for name in (
            "document",
            "photo",
            "audio",
            "video",
            "animation",
            "voice",
            "voice_note",
            "sticker",
            "location",
            "video_note",
            "contact",
            "dice",
            "game",
        ):
            media = getattr(item, name, None)
            if media:
                self.kinds.add("voice" if name == "voice_note" else name)
                if filename := getattr(media, "file_name", None):
                    self.filenames.append(filename)
        if getattr(item, "has_spoiler", False):
            self.kinds.add("spoiler")

    def rich(self, node):
        if isinstance(node, str):
            return node
        if isinstance(node, list):
            return "".join(self.rich(part) for part in node)
        if node is None:
            return ""
        if isinstance(node, types.RichMessageButton):
            self.kinds.add("reply_markup")
            for field_name in ("url", "web_app", "login_url"):
                link = getattr(node, field_name, None)
                if link:
                    self.links.append(getattr(link, "url", link))
        if isinstance(node, types.RichTextUrl):
            self.links.append(node.url)
        if isinstance(node, types.RichTextCustomEmoji):
            self.emoji.append(int(node.custom_emoji_id))
        if isinstance(node, types.RichText):
            self.kinds.add(type(node).__name__.removeprefix("RichText").lower())
        if isinstance(node, types.RichBlock):
            self.media(node)
            if isinstance(node, types.RichBlockPreformatted):
                self.kinds.add("pre")
            if isinstance(
                node, (types.RichBlockBlockQuotation, types.RichBlockExpandableBlockQuotation)
            ):
                self.kinds.add("blockquote")
        # Concatenate inline runs so bolding half a word cannot bypass a filter.
        children = (
            self.rich(getattr(node, key, None))
            for key in (
                "text",
                "expression",
                "alternative_text",
                "button",
                "buttons",
                "summary",
                "items",
                "cells",
                "blocks",
                "caption",
                "credit",
            )
        )
        text = "\n".join(part for part in children if part)
        return text + "\n" if isinstance(node, (types.RichBlock, types.RichMessageButton)) else text


def scan_content(message):
    cached = getattr(message, "_emilia_content", None)
    if isinstance(cached, Content):
        return cached
    data = Content()
    data.formatted(getattr(message, "text", None), getattr(message, "entities", None))
    data.formatted(getattr(message, "caption", None), getattr(message, "caption_entities", None))
    if rich := getattr(message, "rich_message", None):
        data.texts.extend(data.rich(rich.blocks).splitlines())
    if poll := getattr(message, "poll", None):
        for name in ("question", "description", "explanation"):
            data.formatted(getattr(poll, name, None))
            data.media(getattr(poll, name + "_media", None))
        for option in poll.options or ():
            data.formatted(option.text)
            data.media(getattr(option, "media", None))
    if checklist := getattr(message, "checklist", None):
        data.formatted(checklist.title, checklist.entities)
        for task in checklist.tasks or ():
            data.formatted(task.text, task.entities)
    if added := getattr(message, "checklist_tasks_added", None):
        for task in added.tasks or ():
            data.formatted(task.text, task.entities)
        data.kinds.add("checklist")
    if added := getattr(message, "poll_option_added", None):
        data.formatted(added.text)
        data.kinds.add("poll")
    if getattr(message, "live_photo", None):
        data.kinds.update(("photo", "video"))
    if isinstance(message, types.Message):
        message._emilia_content = data
    return data
