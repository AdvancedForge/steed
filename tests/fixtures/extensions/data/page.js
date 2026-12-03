// The extension's own page: the test calls chrome.* here, and reads what
// the page heard (window.heard), passed on from the background.
const EVENTS = {
  bookmarks: ["onCreated", "onRemoved", "onChanged", "onMoved", "onImportBegan", "onImportEnded"],
  history: ["onVisited", "onVisitRemoved"],
  sessions: ["onChanged"],
};
const heard = [];
for (const [api, names] of Object.entries(EVENTS)) {
  for (const name of names) chrome[api][name].addListener((...args) => heard.push([`${api}.${name}`, ...args]));
}
window.heard = heard;
