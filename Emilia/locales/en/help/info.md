+++
title = "Info"
button = "User info"
children = ["stickers"]
+++

# Info

I can look up Telegram users and chats, or save short profile text for members. The saved text belongs to this bot; it does not change a Telegram profile.

Replace `<...>` with required input; `[...]` is optional. Do not type those brackets.

**User commands:**

- `/id`: View chat and sender IDs. Reply to a user or forwarded message to see its IDs.
- `/info [user]`: View your information or someone else's. Reply to them, or give a username, mention, or ID.
- `/ginfo <chat>`: Look up a chat using its ID or username.
- `/github <username>`: Look up a GitHub profile.
- `/setme <text>`: Save profile text for yourself or the member you reply to in a group. Maximum 70 characters.
- `/me [user]`: View saved profile text.
- `/setbio <text>`: Save a bio for yourself or the member you reply to in a group. Maximum 70 characters.
- `/bio [user]`: View a saved bio.

Profile text (`/me`) and bio (`/bio`) are separate saved fields. You can write either for yourself, or reply to a member to write it for them; these setters are not admin-only.

**Examples:**

- Save a short profile:\
  `/setme I like anime.`
- Read it:\
  `/me`

Use the Stickers guide below to find sticker and GIF file IDs.
