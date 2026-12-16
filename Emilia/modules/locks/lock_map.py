from enum import Enum


class ExtendedEnum(Enum):
    @classmethod
    def list(cls):
        return [c.name for c in cls]


class LocksMap(ExtendedEnum):
    all = 1
    album = 2
    audio = 3
    bot = 4
    button = 5
    command = 6
    comment = 7
    contact = 8
    document = 9
    email = 10
    emojigame = 11
    forward = 12
    forwardbot = 13
    forwardchannel = 14
    forwarduser = 15
    game = 16
    gif = 17
    inline = 18
    invitelink = 19
    location = 20
    phone = 21
    photo = 22
    poll = 23
    rtl = 24
    sticker = 25
    text = 26
    url = 27
    video = 28
    videonote = 29
    voice = 30
    reaction = 31
    outsidereaction = 32
    emojicustom = 34
    spoiler = 35
    format = 36
    code = 37
    rich = 38
    checklist = 39
    widget = 40
    livephoto = 41
