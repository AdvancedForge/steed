// In every frame: ask the background where this frame is, as Vimium's
// frames do (sender.tab and sender.frameId), and answer it.
chrome.runtime.sendMessage({ kind: "where" }).then((reply) => {
  document.documentElement.dataset.where = JSON.stringify(reply);
});
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.kind === "which") respond(location.href);
  if (message.kind === "mark") document.documentElement.dataset.marked = "yes";
});
if (window.top === window) {
  // The test asks the top frame (by a page message) to run a step.
  window.addEventListener("message", (event) => {
    if (!event.data || !event.data.ask) return;
    chrome.runtime.sendMessage({ kind: event.data.ask }).then((reply) => {
      document.documentElement.dataset[event.data.ask] = JSON.stringify(reply);
    });
  });
}
