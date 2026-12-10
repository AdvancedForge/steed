"""Stand-ins: what ad blocking serves a page instead of what it blocks.

Filter lists ask for them with $redirect= and $redirect-rule=, by the names
uBlock Origin gives its own ("noop.js", "1x1.gif", "google-ima.js"): an empty
script or page, a see-through image, a silent sound, or a do-nothing version
of an ad or analytics script, so a page that waits for one carries on instead
of breaking. Steed writes its own (none is copied from uBlock Origin); the
names, and what each does, follow uBlock Origin's so lists written for it
work here. A name Steed has no stand-in for is blocked as before.

They come from the steed-resource: scheme, and only to requests ad blocking
sent there: an address without this session's TOKEN is refused, so a page
can't load one by itself to tell Steed apart from other browsers.
"""

import base64
import secrets

from PyQt6.QtCore import QUrl

from browser import webengine

SCHEME = b"steed-resource"
# Registered before the application starts (this module is imported then).
webengine.register_stand_in_scheme(SCHEME)
TOKEN = secrets.token_hex(8)

_JS = b"application/javascript"
_XML = b"text/xml"

# A do-nothing script.
NOOP_JS = "(function() {})();"

# Google Analytics (analytics.js): ga() answers callbacks at once and sends
# nothing; a page's anti-flicker snippet is told it may show the page.
ANALYTICS_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  const tracker = { get: noop, set: noop, send: noop };
  const name = window.GoogleAnalyticsObject || 'ga';
  const queued = window[name] && Array.isArray(window[name].q) ? window[name].q : [];
  const ga = function (...args) {
    const last = args[args.length - 1];
    if (typeof args[0] === 'function') {
      try { args[0](tracker); } catch (error) {}
    } else if (last instanceof Object && typeof last.hitCallback === 'function') {
      try { last.hitCallback(); } catch (error) {}
    }
  };
  Object.assign(ga, {
    create: () => tracker, getByName: () => tracker, getAll: () => [tracker],
    remove: noop, loaded: true,
  });
  window[name] = ga;
  for (const args of queued) { try { ga(...args); } catch (error) {} }
  const layer = window.dataLayer;
  if (layer instanceof Object && layer.hide instanceof Object
      && typeof layer.hide.end === 'function') {
    layer.hide.end();
    layer.hide.end = noop;
  }
})();"""

# The older ga.js (_gaq, _gat).
GA_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  const tracker = new Proxy({}, { get: () => noop });
  window._gat = {
    _anonymizeIp: noop, _createTracker: () => tracker, _forceSSL: noop,
    _getPlugin: noop, _getTracker: () => tracker,
    _getTrackerByName: () => tracker, _getTrackers: () => [tracker],
  };
  const queued = Array.isArray(window._gaq) ? window._gaq : [];
  window._gaq = { push(...items) {
    for (const item of items) {
      if (typeof item === 'function') { try { item(); } catch (error) {} }
    }
    return 0;
  } };
  window._gaq.push(...queued);
})();"""

# Google Tag Manager: events that wait for a callback get it at once.
GTM_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  window.ga = window.ga || noop;
  const layer = window.dataLayer;
  if (!(layer instanceof Object)) return;
  if (layer.hide instanceof Object && typeof layer.hide.end === 'function') {
    layer.hide.end();
    layer.hide.end = noop;
  }
  const answer = (item) => {
    if (item instanceof Object && typeof item.eventCallback === 'function') {
      setTimeout(item.eventCallback, 1);
      item.eventCallback = noop;
    }
  };
  if (Array.isArray(layer)) {
    layer.forEach(answer);
    layer.push = function (...items) {
      items.forEach(answer);
      return Array.prototype.push.apply(this, items);
    };
  }
})();"""

# Google Publisher Tag (googletag): a page that sets up ad slots gets slots
# that show nothing, and its queued commands run.
GPT_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  const chainable = (names, target = {}) => {
    for (const name of names) target[name] = function () { return this; };
    return target;
  };
  const shared = ['addEventListener', 'removeEventListener', 'clear',
    'clearCategoryExclusions', 'clearTagForChildDirectedTreatment',
    'clearTargeting', 'collapseEmptyDivs', 'defineOutOfPagePassback',
    'definePassback', 'disableInitialLoad', 'display', 'enableAsyncRendering',
    'enableLazyLoad', 'enableSingleRequest', 'enableSyncRendering',
    'enableVideoAds', 'refresh', 'set', 'setCategoryExclusion', 'setCentering',
    'setConfig', 'setCookieOptions', 'setForceSafeFrame', 'setLocation',
    'setPrivacySettings', 'setPublisherProvidedId',
    'setRequestNonPersonalizedAds', 'setSafeFrameConfig',
    'setTagForChildDirectedTreatment', 'setTargeting', 'setVideoContent',
    'updateCorrelator'];
  const service = chainable(shared);
  Object.assign(service, {
    get: () => null, getAttributeKeys: () => [], getSlots: () => [],
    getSlotIdMap: () => ({}), getTargeting: () => [], getTargetingKeys: () => [],
    getVideoContent: () => null, isInitialLoadDisabled: () => false,
  });
  const slot = (path = '', sizes = [], element = '') => Object.assign(
    chainable([...shared, 'addService', 'defineSizeMapping', 'setClickUrl',
      'setCollapseEmptyDiv']), {
      getAdUnitPath: () => path, getAttributeKeys: () => [], getContentUrl: () => '',
      getResponseInformation: () => null, getSizes: () => sizes,
      getSlotElementId: () => element, getSlotId: () => ({ getId: () => path }),
      getTargeting: () => [], getTargetingKeys: () => [], getTargetingMap: () => ({}),
    });
  const sizeMapping = () => {
    const builder = { addSize: () => builder, build: () => [] };
    return builder;
  };
  const run = (...commands) => {
    for (const command of commands) {
      if (typeof command === 'function') { try { command(); } catch (error) {} }
    }
    return 0;
  };
  const googletag = window.googletag instanceof Object ? window.googletag : {};
  const queued = Array.isArray(googletag.cmd) ? googletag.cmd : [];
  Object.assign(googletag, {
    apiReady: true, pubadsReady: true, cmd: { push: run },
    companionAds: () => service, content: () => service, pubads: () => service,
    defineOutOfPageSlot: slot, defineSlot: slot, destroySlots: () => true,
    disablePublisherConsole: noop, display: noop, enableServices: noop,
    getConfig: () => ({}), getVersion: () => '', openConsole: noop,
    setAdIframeTitle: noop, setConfig: noop, sizeMapping,
    secureSignalProviders: { push: noop, clearAllCache: noop },
    enums: { OutOfPageFormat: { BOTTOM_ANCHOR: 3, INTERSTITIAL: 5, REWARDED: 4,
      TOP_ANCHOR: 2 } },
  });
  window.googletag = googletag;
  run(...queued);
})();"""

# AdSense (adsbygoogle): ad units count as filled.
ADSBYGOOGLE_JS = r"""(() => {
  'use strict';
  window.adsbygoogle = { loaded: true, push() {} };
  const mark = () => {
    for (const unit of document.querySelectorAll('ins.adsbygoogle')) {
      unit.setAttribute('data-adsbygoogle-status', 'done');
    }
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mark, { once: true });
  } else {
    mark();
  }
})();"""

# Google's video ads (IMA SDK): every ad request ends in "no ads", which
# players treat as an empty ad break and play the video.
IMA_JS = r"""(() => {
  'use strict';
  if (window.google instanceof Object && window.google.ima instanceof Object
      && window.google.ima.AdsLoader) return;
  const VERSION = '3.0.0';
  class Listeners {
    constructor() { this._listeners = []; }
    addEventListener(types, handler, capture, scope) {
      for (const type of [].concat(types)) this._listeners.push([type, handler, scope]);
    }
    removeEventListener(types, handler) {
      const gone = [].concat(types);
      this._listeners = this._listeners.filter(
        ([type, each]) => !(gone.includes(type) && each === handler));
    }
    _fire(type, event) {
      for (const [each, handler, scope] of this._listeners.slice()) {
        if (each !== type || typeof handler !== 'function') continue;
        try { handler.call(scope, event); } catch (error) {
          setTimeout(() => { throw error; });
        }
      }
    }
  }
  class AdError {
    constructor(message, code, type) {
      this.message = message; this.errorCode = code; this.type = type;
    }
    getErrorCode() { return this.errorCode; }
    getVastErrorCode() { return this.errorCode; }
    getInnerError() { return null; }
    getMessage() { return this.message; }
    getType() { return this.type; }
    toString() { return 'AdError ' + this.errorCode + ': ' + this.message; }
  }
  AdError.ErrorCode = {
    ADS_REQUEST_NETWORK_ERROR: 1012, FAILED_TO_REQUEST_ADS: 1005,
    UNKNOWN_AD_RESPONSE: 1010, UNKNOWN_ERROR: 900, VAST_EMPTY_RESPONSE: 1009,
    VAST_LOAD_TIMEOUT: 301, VAST_NO_ADS_AFTER_WRAPPER: 303,
  };
  AdError.Type = { AD_LOAD: 'adLoadError', AD_PLAY: 'adPlayError' };
  class AdErrorEvent {
    constructor(error, context) {
      this.error = error; this.context = context; this.type = 'adError';
    }
    getError() { return this.error; }
    getUserRequestContext() { return this.context === undefined ? {} : this.context; }
  }
  AdErrorEvent.Type = { AD_ERROR: 'adError' };
  class AdEvent {
    constructor(type) { this.type = type; }
    getAd() { return null; }
    getAdData() { return {}; }
  }
  AdEvent.Type = {
    AD_BREAK_READY: 'adBreakReady', AD_BUFFERING: 'adBuffering',
    AD_CAN_PLAY: 'adCanPlay', AD_METADATA: 'adMetadata', AD_PROGRESS: 'adProgress',
    ALL_ADS_COMPLETED: 'allAdsCompleted', CLICK: 'click', COMPLETE: 'complete',
    CONTENT_PAUSE_REQUESTED: 'contentPauseRequested',
    CONTENT_RESUME_REQUESTED: 'contentResumeRequested',
    DURATION_CHANGE: 'durationChange', FIRST_QUARTILE: 'firstQuartile',
    IMPRESSION: 'impression', INTERACTION: 'interaction',
    LINEAR_CHANGED: 'linearChanged', LOADED: 'loaded', LOG: 'log',
    MIDPOINT: 'midpoint', PAUSED: 'pause', RESUMED: 'resume',
    SKIPPABLE_STATE_CHANGED: 'skippableStateChanged', SKIPPED: 'skip',
    STARTED: 'start', THIRD_QUARTILE: 'thirdQuartile', USER_CLOSE: 'userClose',
    VIDEO_CLICKED: 'videoClicked', VIDEO_ICON_CLICKED: 'videoIconClicked',
    VOLUME_CHANGED: 'volumeChange', VOLUME_MUTED: 'mute',
  };
  class AdsManagerLoadedEvent {
    constructor(manager, context) {
      this.manager = manager; this.context = context; this.type = 'adsManagerLoaded';
    }
    getAdsManager() { return this.manager; }
    getUserRequestContext() { return this.context === undefined ? {} : this.context; }
  }
  AdsManagerLoadedEvent.Type = { ADS_MANAGER_LOADED: 'adsManagerLoaded' };
  class AdsManager extends Listeners {}
  for (const name of ['collapse', 'configureAdsManager', 'destroy',
    'discardAdBreak', 'expand', 'focus', 'init', 'pause', 'requestNextAdBreak',
    'resize', 'resume', 'setAdWillAutoPlay', 'setAdWillPlayMuted',
    'setAutoPlayAdBreaks', 'setVolume', 'skip', 'start', 'stop',
    'updateAdsRenderingSettings']) {
    AdsManager.prototype[name] = function () {};
  }
  Object.assign(AdsManager.prototype, {
    getAdSkippableState: () => false, getCuePoints: () => [],
    getCurrentAd: () => null, getCurrentAdCuePoints: () => [],
    getRemainingTime: () => 0, getVolume: () => 1,
    isCustomClickTrackingUsed: () => false, isCustomPlaybackUsed: () => false,
  });
  class ImaSdkSettings {
    constructor() {
      this._values = {
        AutoPlayAdBreaks: true, CompanionBackfill: 'always', CookiesEnabled: true,
        DisableCustomPlaybackForIOS10Plus: false, Locale: 'en',
        NumRedirects: 4, PlayerType: '', PlayerVersion: '', Ppid: '',
        SessionId: '', VpaidMode: 0,
      };
    }
  }
  for (const name of ['AutoPlayAdBreaks', 'CompanionBackfill', 'CookiesEnabled',
    'DisableCustomPlaybackForIOS10Plus', 'Locale', 'NumRedirects', 'PlayerType',
    'PlayerVersion', 'Ppid', 'SessionId', 'VpaidMode']) {
    ImaSdkSettings.prototype['get' + name] = function () { return this._values[name]; };
    ImaSdkSettings.prototype['set' + name] = function (value) { this._values[name] = value; };
  }
  ImaSdkSettings.prototype.getDisableFlashAds = () => true;
  ImaSdkSettings.prototype.setDisableFlashAds = () => {};
  ImaSdkSettings.prototype.isVpaidAdapter = () => false;
  ImaSdkSettings.prototype.setVpaidAllowed = () => {};
  ImaSdkSettings.CompanionBackfillMode = { ALWAYS: 'always', ON_MASTER_AD: 'on_master_ad' };
  ImaSdkSettings.VpaidMode = { DISABLED: 0, ENABLED: 1, INSECURE: 2 };
  class AdsLoader extends Listeners {
    constructor() { super(); this._settings = new ImaSdkSettings(); }
    contentComplete() {}
    destroy() {}
    getSettings() { return this._settings; }
    getVersion() { return VERSION; }
    requestAds(request, context) {
      setTimeout(() => this._fire('adError', new AdErrorEvent(
        new AdError('No ads', AdError.ErrorCode.VAST_EMPTY_RESPONSE,
          AdError.Type.AD_LOAD), context)), 0);
    }
  }
  class AdDisplayContainer { destroy() {} initialize() {} }
  class AdsRenderingSettings {
    constructor() {
      Object.assign(this, { autoAlign: true, bitrate: -1, enablePreloading: false,
        loadVideoTimeout: 8000, mimeTypes: null, playAdsAfterTime: -1,
        restoreCustomPlaybackStateOnAdBreakComplete: false, uiElements: null,
        useStyledLinearAds: false, useStyledNonLinearAds: false });
    }
  }
  class AdsRequest {
    constructor() {
      Object.assign(this, { adTagUrl: '', adsResponse: null,
        forceNonLinearFullSlot: false, linearAdSlotHeight: 0,
        linearAdSlotWidth: 0, nonLinearAdSlotHeight: 0, nonLinearAdSlotWidth: 0,
        vastLoadTimeout: 5000 });
    }
    setAdWillAutoPlay() {}
    setAdWillPlayMuted() {}
    setContinuousPlayback() {}
  }
  class CompanionAdSelectionSettings {}
  CompanionAdSelectionSettings.CreativeType = { ALL: 'All', FLASH: 'Flash', IMAGE: 'Image' };
  CompanionAdSelectionSettings.ResourceType = { ALL: 'All', HTML: 'Html',
    IFRAME: 'IFrame', STATIC: 'Static' };
  CompanionAdSelectionSettings.SizeCriteria = { IGNORE: 'IgnoreSize',
    SELECT_EXACT_MATCH: 'SelectExactMatch', SELECT_NEAR_MATCH: 'SelectNearMatch' };
  window.google = window.google instanceof Object ? window.google : {};
  window.google.ima = {
    AdDisplayContainer, AdError, AdErrorEvent, AdEvent, AdsLoader, AdsManager,
    AdsManagerLoadedEvent, AdsRenderingSettings, AdsRequest,
    CompanionAdSelectionSettings, ImaSdkSettings,
    OmidAccessMode: { DOMAIN: 'domain', FULL: 'full', LIMITED: 'limited' },
    UiElements: { AD_ATTRIBUTION: 'adAttribution', COUNTDOWN: 'countdown' },
    ViewMode: { FULLSCREEN: 'fullscreen', NORMAL: 'normal' },
    settings: new ImaSdkSettings(), VERSION,
  };
})();"""

# Amazon's header bidding (apstag): bids come back empty.
APSTAG_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  const queued = window.apstag instanceof Object && Array.isArray(window.apstag._Q)
    ? window.apstag._Q : [];
  window.apstag = {
    _Q: [], debug: noop, deleteId: noop, dpa: noop, init: noop, renewId: noop,
    rpa: noop, setDisplayBids: noop, targetingKeys: () => [], upa: noop,
    fetchBids(config, callback) {
      if (typeof callback === 'function') setTimeout(() => callback([]), 1);
    },
  };
  for (const [kind, args] of queued) {
    if (kind === 'f') window.apstag.fetchBids(...(args || []));
  }
})();"""

AMAZON_ADS_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  window.amznads = {
    appendScriptTag: noop, appendTargetingToAdServerUrl: noop,
    appendTargetingToQueryString: noop, clearTargetingFromGPTAsync: noop,
    doAllTasks: noop, doGetAdsAsync: noop, doTask: noop, getAds: noop,
    getAdsAsync: noop, getAdsCallback(id, callback) {
      if (typeof callback === 'function') { try { callback(); } catch (error) {} }
    },
    getAdForSlot: noop, getAdsCallbackNormalized: noop, getKeys: () => [],
    getTargeting: () => ({}), getTokens: () => [], renderAd: noop,
    setTargeting: noop, setTargetingForGPTAsync: noop,
    setTargetingForGPTSync: noop, tryGetAdsAsync: noop, updateAds: noop,
  };
  window.amzn_ads = noop;
  window.aax_write = noop;
  window.aax_render_ad = noop;
})();"""

SCORECARD_JS = r"""(() => {
  'use strict';
  window.COMSCORE = { beacon() {}, purge() { window._comscore = []; } };
})();"""

OUTBRAIN_JS = r"""(() => {
  'use strict';
  const noop = () => {};
  window.OBR = window.OBR || {};
  window.OBR.extern = {
    callClicks: noop, callRecs: noop, getCountOfRecs: noop, getStat: noop,
    imageError: noop, manualVideoClicked: noop, onOdbReturn: noop,
    onVideoWidgetReady: noop, refreshSpecificWidget: noop, refreshWidget: noop,
    reloadWidget: noop, researchWidget: noop, returnedError: noop,
    returnedHtmlData: noop, returnedIrdData: noop, returnedJsonData: noop,
    scrollLoad: noop, showDescription: noop, showRecInIframe: noop,
    userZappingMessage: noop, zappingFormAction: noop,
    renderSpaWidgets: noop, video: { getVideoRecs: noop, videoClicked: noop },
  };
})();"""

# A page that asks whether its video ad played hears that it did.
AD_STATUS_JS = "window.google_ad_status = 1;"

# Prebid's "ads.js" check: ads can run, no blocker.
PREBID_ADS_JS = "window.canRunAds = true;\nwindow.isAdBlockActive = false;"

# fingerprintjs2: no fingerprint, without breaking the page that asks.
FINGERPRINT2_JS = r"""(() => {
  'use strict';
  const empty = '';
  class Fingerprint2 {
    get(callback) { setTimeout(() => callback(empty, []), 1); }
  }
  Fingerprint2.get = (options, callback) => {
    callback = typeof options === 'function' ? options : callback;
    if (typeof callback === 'function') setTimeout(() => callback([]), 1);
  };
  Fingerprint2.getPromise = () => Promise.resolve([]);
  Fingerprint2.getV18 = Fingerprint2.get;
  Fingerprint2.x64hash128 = () => empty;
  window.Fingerprint2 = Fingerprint2;
})();"""

# A tiny silent MP3 and a black one-second MP4 (H.264; it plays where
# Steed's video codecs are installed, and fails as blocked media did where
# they aren't). Made with ffmpeg from silence and a black frame.
SILENT_MP3 = (
    "//MQxAAAAANIAAAAAExBTUUzLjEwMFVVVVX/8xLEDQAAA0gAAAAAVVVVVVVVVVVVVVVVVVX/8xDE"
    "GwAAA0gAAAAAVVVVVVVVVVVVVVVVVf/zEMQoAAADSAAAAABVVVVVVVVVVVVVVVVV//MQxDUAAANI"
    "AAAAAFVVVVVVVVVVVVVVVVX/8xDEQgAAA0gAAAAAVVVVVVVVVVVVVVVVVQ=="
)
BLACK_MP4 = (
    "AAAAIGZ0eXBpc29tAAACAGlzb21pc28yYXZjMW1wNDEAAALybW9vdgAAAGxtdmhkAAAAAAAAAAAA"
    "AAAAAAAD6AAAA+gAAQAAAQAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAAAAAAAAAAAAAA"
    "AABAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAkF0cmFrAAAAXHRraGQAAAAD"
    "AAAAAAAAAAAAAAABAAAAAAAAA+gAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAABAAAA"
    "AAAAAAAAAAAAAABAAAAAABAAAAAQAAAAAAAkZWR0cwAAABxlbHN0AAAAAAAAAAEAAAPoAAAAAAAB"
    "AAAAAAG5bWRpYQAAACBtZGhkAAAAAAAAAAAAAAAAAABAAAAAQABVxAAAAAAALWhkbHIAAAAAAAAA"
    "AHZpZGUAAAAAAAAAAAAAAABWaWRlb0hhbmRsZXIAAAABZG1pbmYAAAAUdm1oZAAAAAEAAAAAAAAA"
    "AAAAACRkaW5mAAAAHGRyZWYAAAAAAAAAAQAAAAx1cmwgAAAAAQAAASRzdGJsAAAAwHN0c2QAAAAA"
    "AAAAAQAAALBhdmMxAAAAAAAAAAEAAAAAAAAAAAAAAAAAAAAAABAAEABIAAAASAAAAAAAAAABDExh"
    "dmMgbGlieDI2NAAAAAAAAAAAAAAAAAAAAAAAAAAAGP//AAAANmF2Y0MBZAAK/+EAGWdkAAqscgRe"
    "wEQAAAMABAAAAwAIPEiWEYABAAZo6EOPLIv9+PgAAAAAEHBhc3AAAAABAAAAAQAAABRidHJ0AAAA"
    "AAAAAKAAAACgAAAAGHN0dHMAAAAAAAAAAQAAAAEAAEAAAAAAHHN0c2MAAAAAAAAAAQAAAAEAAAAB"
    "AAAAAQAAABRzdHN6AAAAAAAAABQAAAABAAAAFHN0Y28AAAAAAAAAAQAAAyIAAAA9dWR0YQAAADVt"
    "ZXRhAAAAAAAAACFoZGxyAAAAAAAAAABtZGlyYXBwbAAAAAAAAAAAAAAAAAhpbHN0AAAACGZyZWUA"
    "AAAcbWRhdAAAABBliIEAAr/+98nvwKbr29+B"
)
# See-through images.
GIF_1X1 = "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
PNG_2X2 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAC0lEQVR42mNgQAcAABIAAeRVjecA"
    "AAAASUVORK5CYII="
)
PNG_3X2 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAMAAAACCAYAAACddGYaAAAAC0lEQVR42mNgwAUAABoAAS+Yl6YA"
    "AAAASUVORK5CYII="
)
PNG_32X32 = (
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAGklEQVR42u3BAQEAAACCIP+vbkhA"
    "AQAAAO8GECAAAcm1w7EAAAAASUVORK5CYII="
)


def _vast(version):
    return f'<?xml version="1.0" encoding="UTF-8"?><VAST version="{version}"></VAST>'


VMAP = (
    '<?xml version="1.0" encoding="UTF-8"?><vmap:VMAP '
    'xmlns:vmap="http://www.iab.net/videosuite/vmap" version="1.0"></vmap:VMAP>'
)

# name: (MIME type, content (text, or bytes), other names lists use for it).
STAND_INS = {
    "noop.js": (_JS, NOOP_JS, ("noopjs", "abp-resource:blank-js")),
    "noop.txt": (b"text/plain", "", ("nooptext",)),
    "noop.html": (b"text/html", "<!DOCTYPE html>", ("noopframe",)),
    "noop.css": (b"text/css", "", ()),
    "noop.json": (b"application/json", "{}", ()),
    "empty": (b"text/plain", "", ()),
    "1x1.gif": (
        b"image/gif",
        base64.b64decode(GIF_1X1),
        ("1x1-transparent.gif", "abp-resource:1x1-transparent-gif"),
    ),
    "2x2.png": (
        b"image/png",
        base64.b64decode(PNG_2X2),
        ("2x2-transparent.png", "abp-resource:2x2-transparent-png"),
    ),
    "3x2.png": (
        b"image/png",
        base64.b64decode(PNG_3X2),
        ("3x2-transparent.png", "abp-resource:3x2-transparent-png"),
    ),
    "32x32.png": (
        b"image/png",
        base64.b64decode(PNG_32X32),
        ("32x32-transparent.png", "abp-resource:32x32-transparent-png"),
    ),
    "noop-0.1s.mp3": (
        b"audio/mpeg",
        base64.b64decode(SILENT_MP3),
        ("noopmp3-0.1s", "abp-resource:blank-mp3"),
    ),
    "noop-1s.mp4": (
        b"video/mp4",
        base64.b64decode(BLACK_MP4),
        ("noopmp4-1s", "abp-resource:blank-mp4"),
    ),
    "noop-vmap1.0.xml": (_XML, VMAP, ("noopvmap-1.0", "noop-vmap1.xml")),
    "noop-vast2.xml": (_XML, _vast("2.0"), ("noopvast-2.0",)),
    "noop-vast3.xml": (_XML, _vast("3.0"), ("noopvast-3.0",)),
    "noop-vast4.xml": (_XML, _vast("4.0"), ("noopvast-4.0",)),
    "google-analytics_analytics.js": (
        _JS,
        ANALYTICS_JS,
        ("google-analytics.com/analytics.js", "googleanalytics_analytics.js"),
    ),
    "google-analytics_ga.js": (_JS, GA_JS, ("google-analytics.com/ga.js",)),
    "googletagmanager_gtm.js": (_JS, GTM_JS, ("googletagmanager.com/gtm.js",)),
    "googletagservices_gpt.js": (
        _JS,
        GPT_JS,
        ("googletagservices.com/gpt.js", "googletagservices-gpt"),
    ),
    "googlesyndication_adsbygoogle.js": (
        _JS,
        ADSBYGOOGLE_JS,
        ("googlesyndication.com/adsbygoogle.js", "googlesyndication-adsbygoogle"),
    ),
    "google-ima.js": (
        _JS,
        IMA_JS,
        ("google-ima3", "imasdk.googleapis.com/js/sdkloader/ima3.js"),
    ),
    "amazon_apstag.js": (_JS, APSTAG_JS, ("amazon-adsystem.com/aax2/apstag.js",)),
    "amazon_ads.js": (_JS, AMAZON_ADS_JS, ("amazon-adsystem.com/aax2/amzn_ads.js",)),
    "scorecardresearch_beacon.js": (
        _JS,
        SCORECARD_JS,
        ("scorecardresearch.com/beacon.js",),
    ),
    "outbrain-widget.js": (_JS, OUTBRAIN_JS, ("widgets.outbrain.com/outbrain.js",)),
    "doubleclick_instream_ad_status.js": (
        _JS,
        AD_STATUS_JS,
        ("doubleclick.net/instream/ad_status.js",),
    ),
    "prebid-ads.js": (_JS, PREBID_ADS_JS, ()),
    "fingerprint2.js": (_JS, FINGERPRINT2_JS, ()),
}
# Stand-ins that are scriptlets run on their own (browser/privacy/scriptlets.py):
# name: (the scriptlet, other names).
SCRIPTLET_STAND_INS = {
    "nobab.js": ("nobab", ("bab-defuser.js", "prevent-bab.js")),
    "nofab.js": ("nofab", ("fuckadblock.js-3.2.0",)),
    "popads.js": ("popads-dummy", ("popads.net.js", "popads-dummy.js")),
}
for _name, (_scriptlet, _aliases) in SCRIPTLET_STAND_INS.items():
    STAND_INS[_name] = (_JS, _scriptlet, _aliases)


def content(name):
    """A stand-in's (MIME type, bytes), or None for a name Steed hasn't."""
    found = STAND_INS.get(name)
    if found is None:
        return None
    mime, data, _ = found
    if name in SCRIPTLET_STAND_INS:
        from browser.privacy import scriptlets

        data = scriptlets.standalone(data)
    return mime, data.encode() if isinstance(data, str) else data


def address(name) -> QUrl:
    """Where a request ad blocking sends to a stand-in goes."""
    return QUrl(f"{SCHEME.decode()}:{name}?{TOKEN}")


def add_to(engine) -> None:
    """Tell a compiled filter engine (adblock.Engine) the stand-ins' names:
    a $redirect rule naming one gives back that name (name_in)."""
    for name, (_, _, aliases) in STAND_INS.items():
        engine.add_resource(
            name, "text/plain", base64.b64encode(name.encode()).decode(), list(aliases)
        )


def name_in(redirect) -> str:
    """The stand-in a matched rule's redirect names ("" for none)."""
    if not isinstance(redirect, str) or "," not in redirect:
        return ""
    try:
        name = base64.b64decode(redirect.split(",", 1)[1]).decode()
    except ValueError:
        return ""
    return name if name in STAND_INS else ""


class StandInHandler(webengine.SchemeHandler):
    """Serves stand-ins to the requests ad blocking redirected to them."""

    def handle(self, request):
        url = request.url
        found = content(url.path())
        if found is None or url.query() != TOKEN:
            request.fail("not_found")
            return
        mime, data = found
        # Scripts, images and frames load across origins as they are; what a
        # page fetch()es needs this to read the (empty) answer.
        request.reply(mime, data, {b"Access-Control-Allow-Origin": b"*"})


def install(profile) -> None:
    """Serve stand-ins to a profile's pages (once per profile)."""
    if getattr(profile, "adblock_stand_ins", None) is not None:
        return
    handler = StandInHandler(profile)
    profile.adblock_stand_ins = handler
    webengine.install_scheme(profile, SCHEME, handler)
