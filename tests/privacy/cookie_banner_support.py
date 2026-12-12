"""A synthetic consent banner page, for cookie-banner tests."""

# A page with Cookiebot, which autoconsent recognises through the page's own
# JavaScript (Steed runs those checks).
COOKIEBOT = """<title>start</title>
<script>
window.Cookiebot = {hasResponse: false, dialog: {visible: true}, declined: false,
  withdraw() { return true; }, hide() { return true; }};
</script>
<div id=CybotCookiebotDialog
  style="position:fixed;bottom:0;left:0;right:0;padding:20px;background:#eee">
We use cookies.
<button id=CybotCookiebotDialogBodyLevelButtonLevelOptinDeclineAll
  onclick="Cookiebot.declined=true;Cookiebot.hasResponse=true;
  document.title='rejected';this.parentNode.remove()">Decline</button>
<button id=CybotCookiebotDialogBodyLevelButtonAccept
  onclick="Cookiebot.hasResponse=true;document.title='accepted';
  this.parentNode.remove()">Allow all</button>
</div><p>Article</p>"""
