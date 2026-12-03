// As Vimium's link hints: list the tab's frames, then message each one.
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.kind === "where") {
    respond({ tab: sender.tab ? sender.tab.id : null, frame: sender.frameId });
    return;
  }
  if (message.kind !== "frames") return;
  (async () => {
    const tabId = sender.tab.id;
    const frames = await chrome.webNavigation.getAllFrames({ tabId });
    const found = {};
    for (const frame of frames) {
      found[frame.frameId] = {
        parent: frame.parentFrameId,
        url: frame.url,
        said: await chrome.tabs.sendMessage(tabId, { kind: "which" }, { frameId: frame.frameId }),
      };
    }
    // Without a frame id, to every frame of the tab.
    await chrome.tabs.sendMessage(tabId, { kind: "mark" });
    respond(found);
  })();
  return true;
});
