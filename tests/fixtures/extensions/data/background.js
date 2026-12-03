// Everything the background hears, for the test to ask for ("heard").
const EVENTS = {
  bookmarks: ["onCreated", "onRemoved", "onChanged", "onMoved", "onImportBegan", "onImportEnded"],
  history: ["onVisited", "onVisitRemoved"],
  sessions: ["onChanged"],
};
const heard = [];
for (const [api, names] of Object.entries(EVENTS)) {
  for (const name of names) chrome[api][name].addListener((...args) => heard.push([`${api}.${name}`, ...args]));
}
chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message === "heard") respond(heard.splice(0));
});
