// Trusted, fixed inspection code. Runs in Qt's ApplicationWorld, never MainWorld.
(() => {
    "use strict";
    const request = /* REQUEST */;
    const fail = code => JSON.stringify({error: code});
    // The focused control, following focus into open shadow roots.
    const focused = doc => {
        let active = doc.activeElement;
        for (let depth = 0; active?.shadowRoot?.activeElement && depth < 16; depth++)
            active = active.shadowRoot.activeElement;
        return active;
    };
    // Keys go to whichever document holds page focus. Inside a child frame,
    // its own activeElement survives the page moving focus elsewhere.
    const holdsFocus = (doc, node) => focused(doc) === node && (doc.defaultView === doc.defaultView.top || doc.hasFocus());
    // Payment card fields are the person's alone, like passwords: agents can
    // neither fill them nor submit a form that has one.
    const CARD_NAME = /(card.?(number|num|no)|cc.?(num|number)|\bcvv|\bcvc|\bcsc\b|security.?code)/i;
    const paymentField = node => ["INPUT", "SELECT"].includes(node.tagName) && (
        (node.getAttribute("autocomplete") || "").trim().toLowerCase().split(/\s+/).some(t => t.startsWith("cc-")) ||
        CARD_NAME.test(node.getAttribute("name") || "") || CARD_NAME.test(node.id || ""));
    // A password, however the page draws it: the type attribute (even after a
    // reveal toggle switched it), or text drawn as dots.
    const secretField = node => node.tagName === "INPUT" && (
        node.type === "password" || (node.getAttribute("type") || "").toLowerCase() === "password" ||
        !["", "none"].includes(node.ownerDocument.defaultView.getComputedStyle(node).webkitTextSecurity || ""));
    const sensitiveField = node => secretField(node) || paymentField(node) ||
        (node.tagName === "INPUT" && /card.?(number|num)|security code|cvv|cvc/i.test(
            [node.placeholder, node.getAttribute("aria-label"), node.labels?.[0]?.innerText].join(" ")));
    // Pressing anything near a filled password or card field could send it,
    // through the site's own scripts, so agents may not: near means the same
    // form or, for a control in no form, any field in no form on the page
    // (open shadow roots included).
    const sensitiveNear = node => {
        const form = node.form || node.closest("form");
        const pending = [form || node.ownerDocument];
        for (let seen = 0; pending.length && seen < 5000;) {
            const scope = pending.shift();
            for (const el of scope.querySelectorAll("*")) {
                if (++seen >= 5000) break;
                if (el.shadowRoot) pending.push(el.shadowRoot);
                // Outside any form, fields that are in no form either.
                if (el.tagName === "INPUT" && el.value && (form || !el.form) &&
                    sensitiveField(el) && el.getClientRects().length) return true;
            }
        }
        return false;
    };
    const POINTER_ROLES = ["button", "link", "tab", "menuitem", "menuitemcheckbox", "menuitemradio",
        "switch", "checkbox", "radio", "option", "treeitem", "combobox"];
    // Custom controls moved by arrow keys while focused.
    const ADJUST_ROLES = ["slider", "spinbutton"];
    // Pickers whose value enter sets in the HTML format (constraint html_<type>_value).
    const DATE_TIME_TYPES = ["date", "time", "datetime-local", "month", "week"];
    // Roles that are observed and described but have no supported action.
    const OBSERVED_ROLES = ["textbox", "searchbox", "listbox", "gridcell", ...ADJUST_ROLES];
    const ariaValue = node => String(node.getAttribute("aria-valuetext") || node.getAttribute("aria-valuenow") || "").slice(0, 64);
    const liveFingerprint = node => {
        const attributes = el => Array.from(el.attributes, a => [a.name, a.value]);
        const parent = el => el.parentElement || el.getRootNode()?.host;
        let remainingBytes = 65536;
        const context = el => {
            if (!el) return "";
            const content = el.outerHTML;
            remainingBytes -= content.length;
            if (remainingBytes < 0) return null;
            const ancestors = [];
            for (let ancestor = parent(el); ancestor; ancestor = parent(ancestor)) {
                if (ancestors.length >= 128) return null;
                const values = attributes(ancestor);
                remainingBytes -= JSON.stringify(values).length;
                if (remainingBytes < 0) return null;
                ancestors.push(values);
            }
            return [content, ancestors];
        };
        const own = context(node);
        if (!own) return null;
        if ((node.labels?.length || 0) > 8) return null;
        const labels = Array.from(node.labels || [], context);
        const referenced = attribute => (node.getAttribute(attribute) || "").slice(0, 2048).split(/\s+/).filter(Boolean).slice(0, 8)
            .map(id => context(node.getRootNode().getElementById(id)));
        const references = [referenced("aria-labelledby"), referenced("aria-describedby"), referenced("aria-errormessage")];
        if ([...labels, ...references.flat()].some(value => value === null)) return null;
        const encoded = JSON.stringify([own, node.baseURI, labels, references]);
        return encoded.length <= 65536 ? encoded : null;
    };
    const submission = node => {
        const doc = node.ownerDocument, win = doc.defaultView, form = node.form;
        if (!form || win !== window || node.type !== "submit" ||
            !["BUTTON", "INPUT"].includes(node.tagName)) return {error: "form_unsupported"};
        if (node.matches(":disabled") || node.getAttribute("aria-disabled") === "true" ||
            !node.getClientRects().length || win.getComputedStyle(node).visibility !== "visible")
            return {error: "target_not_editable"};
        // Named form controls can shadow action/method/elements/checkValidity.
        const native = property => Object.getOwnPropertyDescriptor(win.HTMLFormElement.prototype, property).get.call(form);
        const override = (attribute, property, fallback) => node.hasAttribute(attribute) ? node[property] : fallback;
        const action = new URL(override("formaction", "formAction", native("action")) || doc.URL, doc.baseURI);
        const method = override("formmethod", "formMethod", native("method")).toUpperCase();
        const enctype = override("formenctype", "formEnctype", native("enctype"));
        const target = override("formtarget", "formTarget", native("target") || doc.querySelector("base[target]")?.target || "");
        if (!["http:", "https:"].includes(action.protocol) || action.username || action.password || action.href.length > 2048)
            return {error: "form_destination_unsupported"};
        const hasFiles = Array.from(native("elements")).some(c => c.type === "file");
        const multipart = hasFiles && request.upload_available && method === "POST" && enctype === "multipart/form-data";
        if (!["GET", "POST"].includes(method) || (!multipart && enctype !== "application/x-www-form-urlencoded") ||
            !["", "_self"].includes(target)) return {error: "form_unsupported"};
        const elements = native("elements");
        if (elements.length > 200) return {error: "form_control_limit"};
        const uploads = [];
        let fileCount = 0;
        for (const control of elements) {
            if (control.tagName === "INPUT" && sensitiveField(control)) return {error: "sensitive_form_unsupported"};
            if (paymentField(control)) return {error: "sensitive_form_unsupported"};
            if (control.type === "file") {
                if (!multipart || ++fileCount > 1 || control.multiple || control.webkitdirectory)
                    return {error: "sensitive_form_unsupported"};
                if (!control.disabled && control.files.length) {
                    const binding = globalThis.__steedUploadBindings?.get(control);
                    if (control.files.length !== 1 || !binding || binding.file !== control.files[0])
                        return {error: "upload_not_owned"};
                    uploads.push({upload_id:binding.id, name:binding.file.name, size:binding.file.size});
                }
            }
        }
        return {url: action.href, method, file_form:hasFiles, uploads};
    };
    try {
        if (["target", "highlight", "act", "scroll", "form", "submit", "live_prepare", "live_point", "frame_point", "input_layout", "input_prepare", "input_check", "input_observe", "upload_prepare", "upload_observe"].includes(request.mode)) {
            const state = globalThis[request.state_key];
            if (!state || state.snapshot_id !== request.snapshot_id) return fail("stale_snapshot");
            for (const frame of state.frames) {
                frame.dirty ||= frame.observer.takeRecords().length > 0;
                if ((!state.live && frame.dirty) || frame.window.document !== frame.document ||
                    frame.document.URL !== frame.url) return fail("stale_snapshot");
            }
            if (request.mode === "frame_point") {
                // Map a point inside a child frame to this page and require the
                // frame element itself to be topmost there.
                const element = state.frameElements?.get(request.path);
                if (!element || !element.isConnected) return fail("stale_snapshot");
                // The offset is added unscaled, so any transform or zoom on the
                // frame or its ancestors would move the click to other content.
                for (let el = element, depth = 0; el && depth < 256; depth++) {
                    const css = getComputedStyle(el);
                    if (css.transform !== "none" || (css.zoom && css.zoom !== "1") ||
                        (css.scale && css.scale !== "none") || (css.rotate && css.rotate !== "none") ||
                        (css.translate && css.translate !== "none")) return fail("frame_transformed");
                    el = el.parentElement || el.getRootNode()?.host;
                }
                const box = element.getBoundingClientRect(), style = getComputedStyle(element);
                if (Math.abs(box.width - element.offsetWidth) > 1 || Math.abs(box.height - element.offsetHeight) > 1)
                    return fail("frame_transformed");
                // The frame's viewport must be the element's content box.
                const contentWidth = element.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
                const contentHeight = element.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
                if (Math.abs(contentWidth - request.width) > 1 || Math.abs(contentHeight - request.height) > 1)
                    return fail("frame_transformed");
                const x = box.left + element.clientLeft + parseFloat(style.paddingLeft) + request.x;
                const y = box.top + element.clientTop + parseFloat(style.paddingTop) + request.y;
                if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return fail("target_outside_viewport");
                let hit = document.elementFromPoint(x, y);
                for (let depth = 0; hit?.shadowRoot && depth < 8; depth++) {
                    const inner = hit.shadowRoot.elementFromPoint(x, y);
                    if (!inner || inner === hit) break;
                    hit = inner;
                }
                if (hit !== element) return fail("target_obscured");
                return JSON.stringify({x: Math.round(x), y: Math.round(y)});
            }
            if (request.mode === "scroll" && request.node_id) {
                // Scroll the nearest scrollable container of a target, such as
                // a message list or side panel that scrolls inside the page.
                const target = state.targets.get(request.node_id);
                if (!target || !target.node.isConnected) return fail("stale_snapshot");
                let box = target.node;
                for (let depth = 0; box && depth < 256; depth++) {
                    const style = box.ownerDocument.defaultView.getComputedStyle(box);
                    const scrollable = /(auto|scroll|overlay)/.test(style.overflowY + style.overflowX) &&
                        (box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1);
                    if (scrollable) break;
                    box = box.parentElement || box.getRootNode()?.host;
                }
                if (!box || box === box.ownerDocument.documentElement || box === box.ownerDocument.body)
                    return fail("scroll_container_unavailable");
                const before = [box.scrollLeft, box.scrollTop];
                box.scrollBy({left: request.dx, top: request.dy, behavior: "instant"});
                const position = [Math.round(box.scrollLeft), Math.round(box.scrollTop)];
                const changed = before[0] !== position[0] || before[1] !== position[1];
                return JSON.stringify({status: changed ? "applied" : "no_change", changed,
                    input_semantics: "cssom_scroll", scroll_position: position,
                    container_size: [Math.round(box.scrollWidth), Math.round(box.scrollHeight),
                        Math.round(box.clientWidth), Math.round(box.clientHeight)]});
            }
            if (request.mode === "scroll") {
                const frame = state.frames.find(f => f.frame_id === request.frame_id);
                if (!frame) return fail("frame_unavailable");
                const win = frame.window, before = [win.scrollX, win.scrollY];
                win.scrollBy({left: request.dx, top: request.dy, behavior: "instant"});
                const position = [Math.round(win.scrollX), Math.round(win.scrollY)];
                const changed = before[0] !== position[0] || before[1] !== position[1];
                return JSON.stringify({status: changed ? "applied" : "no_change", changed,
                    input_semantics: "cssom_scroll", scroll_position: position});
            }
            const target = state.targets.get(request.node_id);
            if (!target || !target.node.isConnected) return fail("stale_snapshot");
            // Adjusting changes the control's own markup (its value, a moving
            // thumb); after the first key it must stay the same focused element.
            const adjusting = request.operation === "adjust" && ["input_check", "input_observe"].includes(request.mode);
            if (state.live && !adjusting && (!target.fingerprint || liveFingerprint(target.node) !== target.fingerprint))
                return fail("stale_snapshot");
            if (request.mode === "highlight") {
                // browser.ask_person: show the person what the agent means. A
                // ring that ignores the pointer, gone after a few seconds.
                const node = target.node, doc = node.ownerDocument;
                node.scrollIntoView({block: "center", inline: "center", behavior: "instant"});
                const box = node.getBoundingClientRect();
                const ring = doc.createElement("div");
                ring.setAttribute("aria-hidden", "true");
                ring.style.cssText = "position:fixed;pointer-events:none;z-index:2147483647;" +
                    "border:3px solid #e8590c;border-radius:10px;transition:opacity .5s;" +
                    "box-shadow:0 0 0 4px #e8590c40,0 0 0 9999px #00000026;" +
                    `left:${box.left - 7}px;top:${box.top - 7}px;` +
                    `width:${box.width + 14}px;height:${box.height + 14}px`;
                (doc.body || doc.documentElement).appendChild(ring);
                setTimeout(() => { ring.style.opacity = "0"; setTimeout(() => ring.remove(), 600); }, 7000);
                return JSON.stringify({highlighted: true});
            }
            if (["upload_prepare", "upload_observe"].includes(request.mode)) {
                const node = target.node, doc = node.ownerDocument;
                if (node.tagName !== "INPUT" || node.type !== "file" || doc.defaultView !== window ||
                    node.getRootNode() !== doc || node.multiple || node.webkitdirectory || node.matches(":disabled") ||
                    !node.getClientRects().length || getComputedStyle(node).visibility !== "visible")
                    return fail("control_unsupported");
                if (request.mode === "upload_prepare") {
                    node.focus({preventScroll:true});
                    return doc.activeElement === node ? JSON.stringify({prepared:true}) : fail("focus_unavailable");
                }
                if (doc.activeElement !== node || node.files.length !== 1 ||
                    node.files[0].name !== request.name || node.files[0].size !== request.size)
                    return fail("upload_outcome_unknown");
                globalThis.__steedUploadBindings ||= new WeakMap();
                globalThis.__steedUploadBindings.set(node, {id:request.upload_id, file:node.files[0]});
                return JSON.stringify({bound:true});
            }
            if (request.mode === "input_layout") return JSON.stringify({viewport_needed: innerWidth <= 0 || innerHeight <= 0});
            if (["input_prepare", "input_check", "input_observe"].includes(request.mode)) {
                const node = target.node, doc = node.ownerDocument, win = doc.defaultView;
                const tag = node.tagName.toLowerCase(), type = node.type;
                if (node.matches(":disabled") || node.getAttribute("aria-disabled") === "true" ||
                    node.hasAttribute("readonly") || node.getAttribute("aria-readonly") === "true" ||
                    !node.getClientRects().length || win.getComputedStyle(node).visibility !== "visible")
                    return fail("target_not_editable");
                if (request.mode !== "input_prepare" && !holdsFocus(doc, node)) return fail("focus_unavailable");
                if (request.mode === "input_check") return JSON.stringify({valid: true});
                if (request.operation === "adjust") {
                    const role = (node.getAttribute("role") || "").toLowerCase();
                    if (!state.live || win !== window || !ADJUST_ROLES.includes(role) || node.tabIndex < 0)
                        return fail("control_unsupported");
                    if (request.mode === "input_observe") return JSON.stringify({value_text: ariaValue(node)});
                    node.focus({preventScroll: true});
                    if (focused(doc) !== node) return fail("focus_unavailable");
                    const [more, less] = role === "slider" ? ["right", "left"] : ["up", "down"];
                    const keys = Array(Math.abs(request.steps)).fill(request.steps > 0 ? more : less);
                    return JSON.stringify({before: ariaValue(node), keys, adjust: true});
                }
                if (request.operation === "activate" && tag === "input" && ["checkbox", "radio"].includes(type)) {
                    if (request.mode === "input_observe") {
                        state.entered?.set(node, {checked: node.checked});
                        return JSON.stringify({checked: node.checked});
                    }
                    node.focus({preventScroll: true});
                    if (focused(doc) !== node) return fail("focus_unavailable");
                    return JSON.stringify({before: node.checked, keys: ["space"], radio: type === "radio"});
                }
                if (request.operation === "select" && tag === "select" && !node.multiple) {
                    if (request.mode === "input_observe") {
                        state.entered?.set(node, {index: node.selectedIndex});
                        return JSON.stringify({selected_index: node.selectedIndex});
                    }
                    const option = node.options[request.index];
                    const available = opt => !opt.disabled && !opt.closest("optgroup")?.disabled &&
                        !opt.hidden && win.getComputedStyle(opt).display !== "none";
                    if (!option || !available(option)) return fail("option_unavailable");
                    const keys = [];
                    if (node.selectedIndex !== request.index) {
                        keys.push("home");
                        for (let i = 0; i < request.index; i++) if (available(node.options[i])) keys.push("down");
                    }
                    node.focus({preventScroll: true});
                    if (focused(doc) !== node) return fail("focus_unavailable");
                    return JSON.stringify({before: node.selectedIndex, keys});
                }
                return fail("control_unsupported");
            }
            if (request.mode === "live_point") {
                // Pointer activation for custom widgets: the click lands only on
                // the target's visible centre, never on whatever covers it.
                const node = target.node, doc = node.ownerDocument, win = doc.defaultView;
                const role = (node.getAttribute("role") || "").toLowerCase();
                const style = win.getComputedStyle(node);
                // Hover and drag ends may be any visible target, not only widgets.
                const hover = ["hover", "drag"].includes(request.operation);
                if (win !== window || (!hover && !POINTER_ROLES.includes(role)) ||
                    (!hover && node.getAttribute("aria-disabled") === "true") || node.closest("[inert]") ||
                    !node.getClientRects().length || style.visibility !== "visible" ||
                    style.pointerEvents === "none") return fail("control_unsupported");
                node.scrollIntoView({block: "nearest", inline: "nearest"});
                const box = node.getBoundingClientRect();
                if (box.width < 2 || box.height < 2) return fail("control_unsupported");
                const x = box.left + box.width / 2, y = box.top + box.height / 2;
                if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) return fail("target_outside_viewport");
                let hit = doc.elementFromPoint(x, y);
                for (let depth = 0; hit?.shadowRoot && depth < 8; depth++) {
                    const inner = hit.shadowRoot.elementFromPoint(x, y);
                    if (!inner || inner === hit) break;
                    hit = inner;
                }
                let inside = false;
                for (let el = hit, depth = 0; el && depth < 256; depth++) {
                    if (el === node) { inside = true; break; }
                    el = el.parentElement || el.getRootNode()?.host;
                }
                if (!inside) return fail("target_obscured");
                if (request.operation !== "hover" && (sensitiveField(node) || sensitiveNear(node)))
                    return fail("sensitive_form_unsupported");
                return JSON.stringify({x: Math.round(x), y: Math.round(y), width: innerWidth, height: innerHeight});
            }
            if (request.mode === "live_prepare") {
                const node = target.node, doc = node.ownerDocument, win = doc.defaultView;
                if (win !== window || !["BUTTON", "INPUT"].includes(node.tagName) ||
                    (node.tagName === "INPUT" && !["button", "submit"].includes(node.type)) ||
                    node.matches(":disabled") || node.getAttribute("aria-disabled") === "true" ||
                    !node.getClientRects().length || win.getComputedStyle(node).visibility !== "visible")
                    return fail("control_unsupported");
                if (sensitiveNear(node)) return fail("sensitive_form_unsupported");
                node.focus({preventScroll: false});
                return holdsFocus(doc, node) ? JSON.stringify({prepared:true}) : fail("focus_unavailable");
            }
            if (["form", "submit"].includes(request.mode)) {
                const node = target.node, info = submission(node);
                if (info.error) return fail(info.error);
                if (request.mode === "form") return JSON.stringify(info);
                if (info.url !== request.expected.url || info.method !== request.expected.method ||
                    JSON.stringify(info.uploads) !== JSON.stringify(request.expected.uploads))
                    return fail("stale_snapshot");
                const form = node.form, win = node.ownerDocument.defaultView;
                const noValidate = Object.getOwnPropertyDescriptor(win.HTMLFormElement.prototype, "noValidate").get.call(form);
                if (!noValidate && !node.formNoValidate &&
                    !win.HTMLFormElement.prototype.checkValidity.call(form))
                    return JSON.stringify({status: "validation_failed"});
                win.HTMLFormElement.prototype.requestSubmit.call(form, node);
                return JSON.stringify({status: "submitted"});
            }
            if (request.mode === "act") {
                const node = target.node, doc = node.ownerDocument, win = doc.defaultView;
                const style = win.getComputedStyle(node);
                if (node.matches(":disabled") || node.getAttribute("aria-disabled") === "true" ||
                    node.hasAttribute("readonly") || node.getAttribute("aria-readonly") === "true" ||
                    !node.getClientRects().length || style.visibility !== "visible") return fail("target_not_editable");
                const tag = node.tagName.toLowerCase(), type = node.type;
                if (request.operation === "enter") {
                    const editor = state.live && win === window && node.isContentEditable && node.hasAttribute("contenteditable") &&
                        !["INPUT", "TEXTAREA", "SELECT", "OPTION"].includes(node.tagName) && node.getRootNode() === doc;
                    if (tag === "input" && DATE_TIME_TYPES.includes(type)) {
                        // A picker has no text to type into: its value is set in
                        // the HTML format, refused before anything changes when
                        // the field wouldn't take it, then announced as typing is.
                        const check = doc.createElement("input");
                        check.type = type; check.value = request.text;
                        if (check.value !== request.text) return fail("value_format");
                        const before = node.value;
                        node.focus({preventScroll: true});
                        if (focused(doc) !== node) return fail("focus_unavailable");
                        Object.getOwnPropertyDescriptor(win.HTMLInputElement.prototype, "value").set.call(node, request.text);
                        node.dispatchEvent(new win.Event("input", {bubbles: true, composed: true}));
                        node.dispatchEvent(new win.Event("change", {bubbles: true}));
                        const changed = node.value !== before, matches = node.value === request.text;
                        if (changed || matches) state.entered?.set(node, {value: node.value});
                        return JSON.stringify({status: matches ? (changed ? "applied" : "no_change") : "constrained",
                            changed, input_semantics: "value_with_input_events", text_matches: matches});
                    }
                    if (!(editor || tag === "textarea" || (tag === "input" && ["text", "search", "email", "url", "tel"].includes(type))))
                        return fail("control_unsupported");
                    const before = editor ? node.innerText : node.value;
                    node.focus({preventScroll: true});
                    if (editor) {
                        if (focused(doc) !== node) return fail("focus_unavailable");
                        const range = doc.createRange(), selection = doc.getSelection();
                        if (!selection) return fail("focus_unavailable");
                        range.selectNodeContents(node); selection.removeAllRanges(); selection.addRange(range);
                    } else node.select();
                    if (focused(doc) !== node) return fail("focus_unavailable");
                    const accepted = doc.execCommand(request.text ? "insertText" : "delete", false, request.text);
                    const value = editor ? node.innerText : node.value;
                    const changed = value !== before, matches = value === request.text;
                    if (changed || matches) state.entered?.set(node, {value});
                    return JSON.stringify({status: matches ? (changed ? "applied" : "no_change") :
                        (accepted ? "constrained" : "unsupported"), changed,
                        input_semantics: "chromium_editing_command", text_matches: matches});
                }
                return fail("operation_unsupported");
            }
            return JSON.stringify({valid: true});
        }

        const previous = globalThis[request.state_key];
        if (previous) for (const frame of previous.frames) frame.observer.disconnect();
        // What this session put in fields itself lasts from one look to the
        // next (until the page goes), so it can be read back.
        const state = {snapshot_id: request.snapshot_id, live: !!request.live, frames: [], targets: new Map(),
            frameElements: new Map(), entered: previous?.entered || new WeakMap()};
        globalThis[request.state_key] = state;
        const frames = [], limitations = new Set([
            request.live ? "normal_website_scripts_and_network" : "document_scripts_disabled",
            "form_values_omitted", "editable_text_omitted",
            "closed_shadow_roots_not_inspected", "canvas_content_not_inspected",
            "accessibility_tree_not_inspected", "hidden_accessible_references_omitted"
        ]);
        if (request.live) limitations.add("live_targets_revalidated_individually");
        const allowed = new Set(request.origins);
        // A wide look (a search, or reading on) goes further down a long page.
        let remainingText = request.wide ? 240000 : 32000, remainingTargets = request.wide ? 800 : 200;
        let remainingNodes = request.wide ? 60000 : 12000, remainingTargetText = request.wide ? 96000 : 16000;
        // A wide look also marks every section of a long page (text-only reads).
        let remainingOutline = request.wide ? 1000 : 150, remainingOutlineText = request.wide ? 80000 : 12000;
        let remainingShadowRoots = 32;
        const shadowRoots = new WeakSet();
        const shadowFor = (node, depth) => {
            const root = node.shadowRoot;
            if (!root) return null;
            limitations.add("open_shadow_root_present");
            if (depth >= 8 || (!shadowRoots.has(root) && remainingShadowRoots <= 0)) {
                limitations.add("shadow_root_limit"); return null;
            }
            if (!shadowRoots.has(root)) { shadowRoots.add(root); remainingShadowRoots--; }
            return root;
        };

        const clean = (text, limit = 256) => String(text || "").slice(0, limit * 4 + 64)
            .replace(/\s+/g, " ").trim().slice(0, limit);
        const excluded = node => {
            if (!node || node.nodeType !== Node.ELEMENT_NODE) return false;
            return /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|INPUT|TEXTAREA|SELECT|OPTION)$/.test(node.tagName) ||
                node.isContentEditable;
        };
        const hidden = (node, win) => {
            if (node.hidden || node.getAttribute("aria-hidden") === "true") return true;
            const style = win.getComputedStyle(node);
            return style.display === "none" || style.visibility === "hidden" || style.visibility === "collapse";
        };
        const readable = (root, win, limit) => {
            const chunks = [];
            let length = 0;
            const walk = (node, shadowDepth = 0) => {
                if (remainingNodes-- <= 0) { limitations.add("node_limit"); return; }
                if (node.nodeType === Node.TEXT_NODE) {
                    if (node.nodeValue.length > limit - length) limitations.add("text_truncated");
                    const text = clean(node.nodeValue, Math.max(0, limit - length));
                    if (text) { chunks.push(text); length += text.length + 1; }
                    return;
                }
                if (node.nodeType === Node.DOCUMENT_FRAGMENT_NODE) {
                    for (const child of node.childNodes) {
                        if (length >= limit || remainingNodes <= 0) break;
                        walk(child, shadowDepth);
                    }
                    return;
                }
                if (node.nodeType !== Node.ELEMENT_NODE || excluded(node) || hidden(node, win)) return;
                if (node.tagName === "IMG") {
                    const alt = clean(node.getAttribute("alt"), Math.max(0, limit - length));
                    if (alt) { chunks.push(alt); length += alt.length + 1; }
                }
                for (const child of node.childNodes) {
                    if (length >= limit || remainingNodes <= 0) break;
                    walk(child, shadowDepth);
                }
                const shadow = shadowFor(node, shadowDepth);
                if (shadow && length < limit && remainingNodes > 0) walk(shadow, shadowDepth + 1);
            };
            if (root) walk(root);
            if (length >= limit) limitations.add("text_truncated");
            return chunks.join(" ").slice(0, limit);
        };
        const safeUrl = value => {
            try {
                const url = new URL(value);
                url.username = ""; url.password = "";
                return url.href.slice(0, 2048);
            } catch (_) { return ""; }
        };
        const referenceReadable = (node, win) => {
            let depth = 0;
            for (let ancestor = node; ancestor; ancestor = ancestor.parentElement || ancestor.getRootNode()?.host) {
                if (++depth > 128) { limitations.add("accessible_reference_depth_limit"); return ""; }
                if (remainingNodes-- <= 0) { limitations.add("node_limit"); return ""; }
                if (excluded(ancestor) || hidden(ancestor, win)) return "";
            }
            return readable(node, win, 256);
        };
        const labelFor = (node, doc, win) => {
            const labelled = (node.getAttribute("aria-labelledby") || "").slice(0, 2048).split(/\s+/).slice(0, 8)
                .map(id => node.getRootNode().getElementById(id)).filter(Boolean);
            const labelledText = clean(labelled.map(label => referenceReadable(label, win)).join(" "));
            if (labelledText) return labelledText;
            const aria = clean(node.getAttribute("aria-label"));
            if (aria) return aria;
            const labels = [];
            if (node.labels) for (let i = 0; i < Math.min(8, node.labels.length); i++) labels.push(node.labels[i]);
            const label = clean(labels.map(item => referenceReadable(item, win)).join(" "));
            return label || (excluded(node) ? "" : readable(node, win, 256)) || clean(node.getAttribute("title")) ||
                clean(node.getAttribute("placeholder")) || clean(node.getAttribute("name")) || node.tagName.toLowerCase();
        };
        const referenceText = (node, attribute, win) => {
            const root = node.getRootNode();
            const references = (node.getAttribute(attribute) || "").slice(0, 2048).split(/\s+/)
                .filter(Boolean).slice(0, 8).map(id => root.getElementById(id)).filter(Boolean);
            return clean(references.map(item => referenceReadable(item, win)).join(" "));
        };
        const descriptionFor = (node, label, win) => {
            const description = referenceText(node, "aria-describedby", win) || clean(node.getAttribute("aria-description"));
            const title = clean(node.getAttribute("title"));
            return description || (title !== label ? title : "");
        };
        const boundedTargetText = text => {
            const value = clean(text);
            if (value.length > remainingTargetText) limitations.add("target_text_truncated");
            const result = value.slice(0, remainingTargetText);
            remainingTargetText -= result.length;
            return result;
        };
        // Short labels for the outline must not report the page text as truncated.
        const brief = (node, win, limit) => {
            const truncated = limitations.has("text_truncated");
            const value = clean(readable(node, win, limit), limit);
            if (!truncated) limitations.delete("text_truncated");
            return value;
        };
        const LANDMARK_ROLES = new Set(["main", "navigation", "banner", "contentinfo",
            "complementary", "search", "region", "form"]);
        const LANDMARK_TAGS = {main: "main", nav: "navigation", aside: "complementary", search: "search"};
        const name = (node, win) => {
            const ids = (node.getAttribute("aria-labelledby") || "").slice(0, 2048).split(/\s+/)
                .filter(Boolean).slice(0, 8).map(id => node.getRootNode().getElementById(id)).filter(Boolean);
            const labelled = clean(ids.map(item => referenceReadable(item, win)).join(" "), 120);
            return labelled || clean(node.getAttribute("aria-label"), 120);
        };
        const outlineEntry = (node, tag, role, win) => {
            if (/^h[1-6]$/.test(tag) || role === "heading") {
                const level = role === "heading"
                    ? Math.min(6, Math.max(1, parseInt(node.getAttribute("aria-level"), 10) || 2))
                    : Number(tag[1]);
                const text = name(node, win) || brief(node, win, 200);
                return text ? {kind: "heading", level, text} : null;
            }
            let landmark = LANDMARK_ROLES.has(role) ? role : (role ? "" : LANDMARK_TAGS[tag] || "");
            const sectioned = () => node.parentElement?.closest("article,aside,main,nav,section");
            if (!role && tag === "header" && !sectioned()) landmark = "banner";
            if (!role && tag === "footer" && !sectioned()) landmark = "contentinfo";
            if (!role && tag === "section") landmark = "region";
            if (!role && tag === "form") landmark = "form";
            if (landmark) {
                const label = name(node, win);
                // Unnamed regions and forms are not landmarks.
                if ((landmark === "region" || landmark === "form") && !label) return null;
                return {kind: "landmark", role: landmark, text: label};
            }
            if (tag === "img" || role === "img") {
                const alt = clean(node.getAttribute("aria-label") || node.getAttribute("alt"), 160);
                if (alt) return {kind: "image", text: alt};
                if (!node.hasAttribute("alt") || role === "img") limitations.add("unlabelled_images_present");
                return null;
            }
            if (tag === "table" && !["presentation", "none"].includes(role)) {
                const head = node.tHead?.rows[0] || node.rows[0];
                const columns = head ? Array.from(head.cells).slice(0, 12)
                    .filter(cell => cell.tagName === "TH").map(cell => brief(cell, win, 60)) : [];
                const caption = name(node, win) || (node.caption ? brief(node.caption, win, 160) : "");
                return {kind: "table", text: caption, columns, count: Math.min(node.rows.length, 100000)};
            }
            if (tag === "ul" || tag === "ol" || role === "list") {
                const items = Array.from(node.children).filter(child =>
                    child.tagName === "LI" || child.getAttribute("role") === "listitem").length;
                return items >= 2 ? {kind: "list", ordered: tag === "ol", count: items, text: name(node, win)} : null;
            }
            if ((tag === "dialog" && node.open) || role === "dialog" || role === "alertdialog")
                return {kind: "dialog", text: name(node, win) || brief(node.querySelector("h1,h2,h3,[role=heading]") || node, win, 120)};
            const live = (node.getAttribute("aria-live") || "").toLowerCase();
            if (role === "alert" || role === "status" || live === "assertive" || live === "polite") {
                const text = brief(node, win, 200);
                return text ? {kind: role === "alert" || live === "assertive" ? "alert" : "status", text} : null;
            }
            if (tag === "details") {
                const summary = node.querySelector(":scope > summary");
                return {kind: "disclosure", text: summary ? brief(summary, win, 120) : "", expanded: node.open};
            }
            if (role === "tablist") return {kind: "tablist", text: name(node, win)};
            return null;
        };
        const addOutline = (frame, entry) => {
            if (remainingOutline <= 0) { limitations.add("outline_truncated"); return; }
            const size = (entry.text || "").length + (entry.columns || []).join("").length;
            if (size > remainingOutlineText) { limitations.add("outline_truncated"); return; }
            remainingOutline--;
            remainingOutlineText -= size;
            frame.outline.push(entry);
        };
        // The ARIA role a native control exposes when it has no explicit role.
        const implicitRole = (node, tag, type, kind) => {
            if (kind === "editable") return "textbox";
            if (tag === "a") return "link";
            if (tag === "textarea") return "textbox";
            if (tag === "select") return node.multiple || node.size > 1 ? "listbox" : "combobox";
            if (tag === "button") return "button";
            if (tag !== "input") return kind;
            if (["submit", "button", "reset", "image"].includes(type)) return "button";
            if (type === "checkbox" || type === "radio") return type;
            if (type === "search") return node.hasAttribute("list") ? "combobox" : "searchbox";
            if (type === "number") return "spinbutton";
            if (type === "range") return "slider";
            if (type === "file") return "file";
            if (["", "text", "email", "tel", "url", "password"].includes(type))
                return node.hasAttribute("list") ? "combobox" : "textbox";
            return kind;
        };
        const stateOf = node => {
            const states = [];
            const checked = (node.getAttribute("aria-checked") || "").toLowerCase();
            if (checked === "true") states.push("checked");
            else if (checked === "false") states.push("unchecked");
            else if (checked === "mixed") states.push("mixed");
            const popup = (node.getAttribute("aria-haspopup") || "false").toLowerCase();
            if (popup !== "false" && popup !== "") states.push("has_popup");
            if (node.getAttribute("aria-busy") === "true" || node.closest?.("[aria-busy=true]")) states.push("busy");
            const expanded = node.getAttribute("aria-expanded");
            if (expanded === "true") states.push("expanded");
            else if (expanded === "false") states.push("collapsed");
            if (node.getAttribute("aria-pressed") === "true") states.push("pressed");
            if (node.getAttribute("aria-selected") === "true") states.push("selected");
            const current = (node.getAttribute("aria-current") || "false").toLowerCase();
            if (current !== "false" && current !== "") states.push("current");
            return states;
        };
        const inspectFrame = (win, parent, path, inheritedOrigin) => {
            if (frames.length >= 16 || path.split("/").length > 8) {
                limitations.add("frame_limit"); return;
            }
            const doc = win.document;
            if (!doc.documentElement || doc.readyState === "loading") throw new Error("not ready");
            const url = doc.URL;
            const origin = url === "about:blank" || url === "about:srcdoc"
                ? inheritedOrigin : new URL(url).origin;
            const frameId = request.snapshot_id + ":frame:" + frames.length;
            const frame = {frame_id: frameId, parent_frame_id: parent, path, url: safeUrl(url),
                origin, text: "", targets: [], outline: [], limitations: []};
            frames.push(frame);
            if (origin !== "about:blank" && !allowed.has(origin)) {
                frame.limitations.push("frame_origin_out_of_scope"); return;
            }
            const tracked = {window: win, document: doc, url, frame_id: frameId, dirty: false};
            tracked.observer = new win.MutationObserver(() => { tracked.dirty = true; });
            tracked.observer.observe(doc, {subtree: true, childList: true, characterData: true, attributes: true});
            state.frames.push(tracked);
            const scroller = doc.scrollingElement || doc.documentElement;
            const bound = value => Math.max(0, Math.min(10000000, Math.round(value || 0)));
            frame.scroll = {x: bound(win.scrollX), y: bound(win.scrollY),
                width: bound(scroller.scrollWidth), height: bound(scroller.scrollHeight),
                viewport_width: bound(win.innerWidth), viewport_height: bound(win.innerHeight)};
            // Lazy and virtualized content often appears only after scrolling down.
            if (frame.scroll.height - (frame.scroll.y + frame.scroll.viewport_height) > 8)
                limitations.add("more_content_below");
            frame.text = readable(doc.body || doc.documentElement, win, remainingText);
            remainingText = Math.max(0, remainingText - frame.text.length);

            const frameElements = [];
            const inspectTree = (root, shadowDepth = 0) => {
                const walker = doc.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
                let node = walker.currentNode;
                while (node && remainingNodes-- > 0) {
                    if (node.nodeType !== Node.ELEMENT_NODE) { node = walker.nextNode(); continue; }
                    // Observe an editor's boundary/label, never its text or descendants.
                    if (hidden(node, win)) {
                        node = walker.nextSibling();
                        while (!node && walker.parentNode()) node = walker.nextSibling();
                        continue;
                    }
                    const tag = node.tagName.toLowerCase(), type = clean(node.getAttribute("type"), 32).toLowerCase();
                    const editable = node.isContentEditable;
                    if ((tag === "iframe" || tag === "frame") && frameElements.length < 16) frameElements.push(node);
                    if (node.tagName === "SLOT") limitations.add("shadow_slot_order_approximate");
                    if (tag === "canvas") limitations.add("canvas_present");
                    if (["img", "svg", "video"].includes(tag)) limitations.add("visual_content_present");
                    const role = clean(node.getAttribute("role"), 64).toLowerCase();
                    const entry = outlineEntry(node, tag, role, win);
                    if (entry) addOutline(frame, entry);
                    let kind = "", operations = [], href = null, formAction = null, formMethod = null;
                    const constraints = [];
                    if (editable && !["input", "textarea", "select", "option"].includes(tag)) {
                        kind = "editable";
                        constraints.push("values_omitted");
                        limitations.add("editable_controls_present");
                        if (request.live && win === window && node.isContentEditable && node.hasAttribute("contenteditable")) {
                            operations = ["enter"];
                            constraints.push("website_handlers_can_change_data");
                        }
                        else constraints.push("editable_control_actions_unavailable");
                    } else if (tag === "a" && node.hasAttribute("href")) {
                        kind = "link";
                        const link = new URL(node.href, doc.baseURI);
                        if (link.href.length > 2048) constraints.push("link_url_too_long");
                        else if ((link.protocol === "http:" || link.protocol === "https:") && !link.username && !link.password) {
                            href = safeUrl(link.href); operations = ["navigate"];
                        } else constraints.push("unsupported_link_url");
                    } else if (tag === "button") { kind = "button"; operations = ["activate"]; }
                    else if (tag === "input" && type !== "hidden") {
                        kind = type === "checkbox" || type === "radio" ? type : "input";
                        operations = [kind === "input" ? "enter" : "activate"];
                        if (sensitiveField(node)) { constraints.push("sensitive_field", "values_omitted"); operations = []; }
                        if (type === "file") {
                            constraints.push("values_omitted");
                            operations = request.upload_available && win === window && node.getRootNode() === doc &&
                                !node.multiple && !node.webkitdirectory ? ["upload"] : [];
                            if (!operations.length) constraints.push("file_actions_unavailable");
                        }
                        if (type === "submit" || type === "button") { kind = "button"; operations = ["activate"]; }
                    } else if (tag === "textarea") { kind = "textarea"; operations = ["enter"]; }
                    else if (tag === "select") {
                        kind = "select"; operations = ["select"];
                        if (paymentField(node)) { constraints.push("sensitive_field"); operations = []; }
                    }
                    else if (POINTER_ROLES.includes(role) || OBSERVED_ROLES.includes(role)) {
                        kind = "custom";
                        if (request.live && win === window && POINTER_ROLES.includes(role)) {
                            operations = ["activate"];
                            constraints.push("pointer_activation", "website_handlers_can_change_data");
                        } else if (request.live && win === window && ADJUST_ROLES.includes(role) && node.tabIndex >= 0) {
                            operations = ["adjust"];
                            constraints.push("keyboard_adjustment", "website_handlers_can_change_data");
                        } else {
                            constraints.push("custom_control_unsupported");
                            limitations.add("custom_controls_present");
                        }
                    }
                    if (kind) {
                        if (kind === "button") {
                            const info = submission(node);
                            if (!info.error) {
                                operations = ["submit"];
                                const destination = new URL(info.url);
                                destination.search = ""; destination.hash = "";
                                formAction = destination.href; formMethod = info.method;
                            }
                            else if (request.live && !node.form && (tag === "button" || type === "button")) {
                                operations = ["activate"];
                                constraints.push("website_handlers_can_change_data");
                            }
                            else { operations = []; constraints.push(info.error); }
                        }
                        if (kind === "input" && DATE_TIME_TYPES.includes(node.type))
                            constraints.push("html_" + node.type.replace("-", "_") + "_value");
                        else if (kind === "input" && !["text", "search", "email", "url", "tel", "password", "file"].includes(node.type))
                            constraints.push("control_unsupported");
                        if (kind === "select" && node.multiple) constraints.push("multiple_selection_unsupported");
                        if (node.getRootNode() !== doc) {
                            // Controls in open shadow roots of the main document act
                            // like others; forms and uploads stay light-DOM only.
                            // Rich editors stay light-DOM only, matching the editing path.
                            operations = win === window && kind !== "editable"
                                ? operations.filter(op => !["submit", "upload"].includes(op)) : [];
                            constraints.push(operations.length ? "shadow_control" : "shadow_control_actions_unavailable");
                        }
                        if (remainingTargets <= 0) limitations.add("targets_truncated");
                        else {
                            const enabled = !node.matches(":disabled") && node.getAttribute("aria-disabled") !== "true";
                            const readOnly = node.hasAttribute("readonly") || node.getAttribute("aria-readonly") === "true";
                            if (!enabled) constraints.push("disabled");
                            if (readOnly) constraints.push("read_only");
                            const nodeId = "node:" + state.targets.size;
                            const fingerprint = request.live ? liveFingerprint(node) : null;
                            if (request.live && !fingerprint) {
                                constraints.push("live_target_context_limit");
                                limitations.add("live_target_context_limit");
                                operations = [];
                            }
                            state.targets.set(nodeId, {node, fingerprint});
                            const label = boundedTargetText(labelFor(node, doc, win));
                            const invalidState = (node.getAttribute("aria-invalid") || "false").trim().toLowerCase();
                            const invalid = invalidState !== "false" && invalidState !== "";
                            // Custom sliders and meters report their position; native
                            // control values stay omitted.
                            let valueText = kind === "custom" && ["slider", "spinbutton"].includes(role)
                                ? clean(ariaValue(node), 64) : "";
                            const states = stateOf(node);
                            // A field this session filled itself reads back while it
                            // still holds that; changed since (the site reformatted it,
                            // or the person typed over it) is said, not shown.
                            const entered = state.entered.get(node);
                            if (entered && !sensitiveField(node)) {
                                const kept = "checked" in entered ? node.checked === entered.checked
                                    : "index" in entered ? node.selectedIndex === entered.index
                                    : (kind === "editable" ? node.innerText : node.value) === entered.value;
                                constraints.push(kept ? "entered_value_kept" : "entered_value_changed");
                                if (kept && "checked" in entered && !states.some(s => ["checked", "unchecked", "mixed"].includes(s)))
                                    states.push(node.checked ? "checked" : "unchecked");
                                else if (kept && "index" in entered) valueText = clean(node.options[node.selectedIndex]?.text, 256);
                                else if (kept && "value" in entered) valueText = clean(entered.value, 256);
                            }
                            const required = (["input", "textarea", "select", "checkbox", "radio"].includes(kind) && node.hasAttribute("required")) ||
                                (node.getAttribute("aria-required") || "").trim().toLowerCase() === "true";
                            frame.targets.push({node_id: nodeId, kind, role: role || implicitRole(node, tag, type, kind),
                                label, description: boundedTargetText(descriptionFor(node, label, win)), required, invalid,
                                error_message: invalid ? boundedTargetText(referenceText(node, "aria-errormessage", win)) : "",
                                enabled, read_only: readOnly, href, states, value_text: valueText,
                                operations, constraints, form_action: formAction, form_method: formMethod});
                            remainingTargets--;
                        }
                    }
                    if (editable) {
                        node = walker.nextSibling();
                        while (!node && walker.parentNode()) node = walker.nextSibling();
                        continue;
                    }
                    const shadow = shadowFor(node, shadowDepth);
                    if (shadow) {
                        tracked.observer.observe(shadow, {subtree: true, childList: true, characterData: true, attributes: true});
                        inspectTree(shadow, shadowDepth + 1);
                    }
                    node = walker.nextNode();
                }
            };
            inspectTree(doc.documentElement);
            if (remainingNodes <= 0) limitations.add("node_limit");

            let index = 0;
            for (const element of frameElements) {
                if (index >= 16 || frames.length >= 16) { limitations.add("frame_limit"); break; }
                const childPath = path + "/" + index++;
                state.frameElements.set(childPath, element);
                if (hidden(element, win)) continue;
                try { inspectFrame(element.contentWindow, frameId, childPath, origin); }
                catch (_) {
                    frames.push({frame_id: request.snapshot_id + ":frame:" + frames.length,
                        parent_frame_id: frameId, path: childPath, url: safeUrl(element.src), origin: "",
                        text: "", targets: [], outline: [], limitations: ["frame_inaccessible_or_not_ready"]});
                }
            }
        };
        inspectFrame(window, null, "main", "about:blank");
        return JSON.stringify({snapshot_id: request.snapshot_id, title: clean(document.title, 512),
            frames, limitations: [...limitations]});
    } catch (_) { return fail(request.mode === "target" ? "stale_snapshot" : "inspection_unavailable"); }
})();
