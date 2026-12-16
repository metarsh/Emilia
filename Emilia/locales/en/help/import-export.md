+++
button = "Backups"
title = "Import-Export"
+++

# Import and export

I can export your group's saved settings so you can keep a backup or transfer them with a JSON file.

**Owner commands:**

- `/export`: Download the group's settings as JSON.
- `/import`: Reply to an exported JSON document to restore its settings.
- `/chatreset`: Delete the group's saved configuration after confirmation. This cannot be undone.

**Examples:**

- Make a backup:\
  `/export`
- Restore it. Reply to the JSON document:\
  `/import`

Importing can replace saved settings. Keep a backup before importing or resetting. An import does not transfer CAPTCHA verification, pending challenges, or links to existing welcome messages between chats.
