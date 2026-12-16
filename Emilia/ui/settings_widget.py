from html import escape

from pyrogram.enums import ParseMode


def preview_html(values):
    rows = "".join(
        f'<label>{name}<input type="checkbox" {"checked" if enabled else ""}></label>'
        for name, enabled in (
            ("Welcome", values.welcome),
            ("Antiflood", values.antiflood),
            ("CAPTCHA", values.captcha),
        )
    )
    return (
        """<!doctype html><meta charset=utf-8><style>
body{font:16px system-ui;background:#152333;color:white;margin:0;padding:14px}
label{display:flex;justify-content:space-between;padding:9px 0}
input{width:20px;accent-color:#7dd5ec}p{font-size:14px;color:#b5d5ec}
</style>"""
        + rows
        + """<p></p><script>
const boxes=[...document.querySelectorAll('input')];
function update(){
 document.querySelector('p').textContent=
 (boxes[2].checked?'Verify newcomers. ':'')+
 (boxes[0].checked?'Send a greeting. ':'')+
 (boxes[1].checked?'Limit repeated messages.':'') || 'No automatic actions.';
}
boxes.forEach(b=>b.onchange=update);update();
</script>"""
    )


async def send_preview(client, user, title, values):
    return await client.send_widget(
        user,
        preview_html(values),
        width=320,
        height=218,
        caption=f"<b>{escape(title)}</b>\n\nTry the switches here. Only Group settings saves changes.",
        parse_mode=ParseMode.HTML,
        allow_queries=False,
        protect_content=True,
    )
