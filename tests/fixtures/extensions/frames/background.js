// The frames' navigation events, for the test to ask for ("heard").
const heard = [];
for (const name of ["onBeforeNavigate", "onCommitted", "onDOMContentLoaded", "onCompleted"]) {
  chrome.webNavigation[name].addListener((details) => {
    if (details.frameId > 0) heard.push({ event: name, ...details });
  });
}

// As Vimium's link hints: list the tab's frames, then message each one.
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.kind === "where") {
    respond({ tab: sender.tab ? sender.tab.id : null, frame: sender.frameId });
    return;
  }
  const tabId = sender.tab && sender.tab.id;
  const steps = {
    heard: async () => heard,
    frames: async () => {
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
      return found;
    },
    // Scripts and styles the extension puts in every frame, or in one.
    inject: async () => {
      const every = await chrome.scripting.executeScript({
        target: { tabId, allFrames: true },
        func: async () => {
          await new Promise((done) => setTimeout(done, 50));
          return location.href;
        },
      });
      const deep = (await chrome.webNavigation.getAllFrames({ tabId })).find((f) => f.url.endsWith("?deep"));
      const one = await chrome.scripting.executeScript({
        target: { tabId, frameIds: [deep.frameId] },
        files: ["registered.js"],
      });
      await chrome.scripting.insertCSS({ target: { tabId, allFrames: true }, css: "p { outline: 2px solid red; }" });
      await chrome.scripting.registerContentScripts([{
        id: "registered", matches: ["http://127.0.0.1/*", "http://localhost/*"], js: ["registered.js"],
        allFrames: true, matchOriginAsFallback: true, runAt: "document_end",
      }]);
      return { every, one, deep: deep.frameId };
    },
  };
  if (!steps[message.kind]) return;
  steps[message.kind]().then(respond, (error) => respond({ error: error.message }));
  return true;
});
