"""AFK-only replies to new, identifiable messages in an allowed open Discord chat."""
import json
import re
import time
from nova.config import AFK_REPLY_CONTACTS, AFK_SELF_NAME, AFK_REPLY_TEXT, AFK_REPLY_COOLDOWN_S
from nova.utils import afk
from nova.utils.desktop import window_info, _powershell


def read_discord_message(window):
    """Require stable message/author IDs; never infer incoming messages from generic UI text."""
    if window.get("process", "").lower() not in {"discord.exe", "discordcanary.exe", "discordptb.exe"}:
        return None
    script = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]HWND)
$all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
$latest = $null
foreach ($e in $all) {
 $id = $e.Current.AutomationId
 if ($id -match '^chat-messages-\d+-(\d+)$' -and -not $e.Current.IsOffscreen) {
  $messageId = $Matches[1]
  $author = $null
  $content = $null
  $children = $e.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  foreach ($child in $children) {
   if ($child.Current.AutomationId -like 'message-username-*') { $author = $child.Current.Name }
   if ($child.Current.AutomationId -like 'message-content-*') { $content = $child.Current.Name }
  }
  if ($author -and $content) { $latest = @{id=$messageId; author=$author; text=$content} }
 }
}
if ($null -ne $latest) { $latest | ConvertTo-Json -Compress }
""".replace("HWND", str(int(window["hwnd"])))
    try:
        result = _powershell(script)
        return json.loads(result) if result else None
    except Exception:
        return None


class AfkReplyMonitor:
    def __init__(self):
        self.window = None
        self.seen = None
        self.last_sent = {}
        self.status = "Waiting for AFK."

    def check(self):
        if not afk.is_afk():
            self.window, self.seen = None, None
            self.status = "User present; automatic replies disabled."
            return
        if not AFK_REPLY_CONTACTS or not AFK_SELF_NAME:
            self.status = "Configure AFK_REPLY_CONTACTS and AFK_SELF_NAME before automatic replies."
            return
        current = window_info()
        if current.get("process", "").lower() not in {"discord.exe", "discordcanary.exe", "discordptb.exe"}:
            self.status = "AFK; no foreground Discord conversation."
            return
        title = current.get("title", "").casefold()
        if "current conversation only" not in AFK_REPLY_CONTACTS and not any(
                re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", title) for name in AFK_REPLY_CONTACTS):
            self.status = "AFK; this conversation is outside the reply allowlist."
            return
        identity = (current.get("hwnd"), current.get("title"))
        message = read_discord_message(current)
        if not message:
            self.status = "Discord did not expose a verifiable incoming message; nothing sent."
            return
        if self.window != identity:
            # Establish a baseline. Never auto-reply to historical messages on entering AFK.
            self.window, self.seen = identity, message["id"]
            self.status = "AFK; watching this conversation for a new incoming message."
            return
        if message["id"] == self.seen:
            return
        self.seen = message["id"]
        if message["author"].casefold() == AFK_SELF_NAME.casefold():
            return
        now = time.monotonic()
        if now - self.last_sent.get(identity, float("-inf")) < AFK_REPLY_COOLDOWN_S:
            return
        from nova.skills.messages import send_afk_reply
        result = send_afk_reply(AFK_REPLY_TEXT, current, message["id"], read_discord_message)
        self.status = result
        if result == "AFK reply sent.":
            self.last_sent[identity] = now
        from nova.utils.session import get_session
        if get_session():
            get_session().event("afk_reply", result=result, conversation=current["title"])
