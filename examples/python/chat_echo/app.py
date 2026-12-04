# A chat that repeats what you type, with a few slash commands. It needs no API key,
# so it shows how a shinychat chat works before you connect it to a model. To chat
# with a real model, see chatlas (https://posit-dev.github.io/chatlas/).
#
# Type `/` in the chat box to see the commands.

from shiny.express import ui
from shinychat.express import Chat

ui.page_opts(title="Echo chat", fillable=True)

chat = Chat(id="chat", history=False)
chat.ui(
    greeting="I repeat what you type. Type `/` to see the commands.",
    drawer=False,
    show_history=False,
)


@chat.on_user_submit
async def _(user_input: str):
    await chat.append_message(f"You said: {user_input}")


@chat.slash_command("reverse", "Repeat your message backwards")
async def _(text: str):
    await chat.append_message(text[::-1] if text else "Type some text after /reverse.")


@chat.slash_command("shout", "Repeat your message in capital letters")
async def _(text: str):
    await chat.append_message(text.upper() if text else "Type some text after /shout.")


# echo=False: the command is not added to the chat as a message of its own.
@chat.slash_command("clear", "Clear the chat", echo=False)
async def _():
    await chat.clear_messages()
