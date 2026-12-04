# This app chats with Claude through chatlas (https://posit-dev.github.io/chatlas/).
# chatlas and the anthropic SDK are not part of Shinylive, so requirements.txt asks
# micropip to install `chatlas[anthropic]` from PyPI when the app starts.
#
# Everything runs in your browser. Your API key stays in this page and is sent only
# to api.anthropic.com. Get a key at https://console.anthropic.com/.
#
# Two things make the anthropic SDK work in the browser:
#
# * In Pyodide, the SDK's HTTP client sends requests with the browser's fetch().
# * The Anthropic API answers a request from a web page only when the request has
#   the `anthropic-dangerous-direct-browser-access: true` header. The "dangerous"
#   part is a warning: any key you put in a web page can be read by whoever uses
#   that page. Never put your own key in an app you share. Ask each user for theirs.
#
# Organizations with custom data retention settings (such as zero data retention)
# can't call the API from a web page. Keys from those organizations get a
# "401 CORS requests are not allowed for this Organization" error.

import warnings

from chatlas import ChatAnthropic
from shiny import reactive
from shiny.express import input, ui
from shinychat.express import Chat

# The anthropic SDK passes connection settings that the browser handles itself, so
# httpx2 warns that it ignores them. The warning is harmless.
warnings.filterwarnings(
    "ignore", message="The following transport option", category=UserWarning
)

MODELS = {
    "claude-opus-5-5": "Claude Opus 5.5",
    "claude-sonnet-5-5": "Claude Sonnet 5.5",
    "claude-haiku-5-5": "Claude Haiku 5.5",
}

ui.page_opts(title="Chat with Claude", fillable=True)

with ui.sidebar():
    ui.input_password("api_key", "Anthropic API key", placeholder="sk-ant-...")
    ui.input_select("model", "Model", MODELS)
    ui.markdown(
        "Your key stays in this browser tab and is sent only to "
        "`api.anthropic.com`. Changing the key or model starts a new conversation."
    )
    ui.markdown(
        "⚠️ Keys from organizations with custom data retention settings can't be "
        "used from a web page, so the API rejects them."
    )

chat = Chat(id="chat", history=False)
chat.ui(
    greeting=(
        "Enter your Anthropic API key in the sidebar, then ask me anything. "
        "No key? Try the Echo chat example to see how the chat works."
    ),
    drawer=False,
    show_history=False,
)


@reactive.calc
def client():
    api_key = input.api_key().strip()
    if api_key == "":
        return None
    return ChatAnthropic(
        model=input.model(),
        api_key=api_key,
        system_prompt="You are a friendly assistant. Keep answers short.",
        kwargs={
            "default_headers": {"anthropic-dangerous-direct-browser-access": "true"}
        },
    )


@reactive.effect
@reactive.event(client, ignore_init=True)
async def _():
    # A new client has no memory of the old conversation, so clear the screen too.
    await chat.clear_messages()


@chat.on_user_submit
async def _(user_input: str):
    chat_client = client()
    if chat_client is None:
        await chat.append_message(
            "Please enter your Anthropic API key in the sidebar first."
        )
        return
    response = await chat_client.stream_async(user_input)
    await chat.append_message_stream(response)
