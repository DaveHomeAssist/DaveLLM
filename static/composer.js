// composer.js: sending, streaming, redo, edit and resend, message rendering, attachments
// Classic script loaded after app.js (see index.html); it shares app.js globals and
// runs no code that app.js needs before init(). DLQ-18 split it out of app.js.

const documentReads = new WeakMap();

// ---------------------------------------------
// MESSAGE FLOW
// ---------------------------------------------
// DLQ-97: the router reads the text of a PDF or Word file (`davellm_documents.py`), for a chat attachment
// and for a project reference alike.
function isDocument(file) {
    const type = (file.type || "").split(";")[0].trim().toLowerCase();
    return /\.(pdf|docx|docm)$/i.test(file.name.trim()) || [
        "application/pdf", "application/vnd.ms-word.document.macroenabled.12",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ].includes(type);
}

function documentWarning(file) {
    if (!file) return "";
    if (isDocument(file)) {
        return file.size > 10 * 1024 * 1024 ? `${file.name} is too large. PDF and Word files can be up to 10 MB each.` : "";
    }
    const type = (file.type || "").split(";")[0].trim().toLowerCase();
    if (/\.doc$/i.test(file.name.trim()) || type === "application/msword") {
        return "DaveLLM can’t read old Word files (.doc). Save it as .docx or PDF and choose that instead.";
    }
    return "";
}

// The size check, the project preview and Send ask for the same attachment again and again, so a
// document is read once. A read that failed on the way is not kept, and the next one asks again.
function documentRead(file) {
    if (documentReads.has(file)) return documentReads.get(file);
    const read = { waiting: true };
    documentReads.set(file, read);
    read.result = (async () => {
        const form = new FormData();
        form.append("file", file);
        try {
            const res = await fetch(routerEndpoint("/documents/text"), { method: "POST", headers: authHeaders(), body: form });
            if (res.ok) return { text: (await res.json()).text };
            if (res.status !== 422) documentReads.delete(file);
            return { warning: `${file.name}: ${httpErrorMessage(res.status, await res.text())}` };
        } catch {
            documentReads.delete(file);
            return { warning: `Could not read ${file.name}, because the router did not answer. Try again.` };
        } finally {
            read.waiting = false;
        }
    })();
    return read;
}

// check_chat_images counts the entire data URL. Three such URLs also fit the
// router's 20 MiB combined image allowance and 32 MiB request body.
function composerImageWarning(images) {
    if (images.length > 3) return "Attach up to 3 images per message. Remove an image and try again.";
    for (const image of images) {
        const { file, image_url: url } = image;
        if (image.warning) return image.warning;
        const length = url ? url.length : `data:${file.type};base64,`.length + 4 * Math.ceil(file.size / 3);
        if (length > 5 * 1024 * 1024) {
            return `${file?.name || "Image"} is too large. Choose a smaller image (5 MiB including base64 encoding).`;
        }
    }
    return "";
}

// ChatRequest and ChatSizeCheckRequest count Unicode code points, including
// the file headings and Support. Stop counting as soon as the draft is over.
function composerPromptWarning(prompt) {
    if (prompt.length <= 100_000) return "";
    let count = 0;
    for (const character of prompt) {
        if (++count > 100_000) return "The message and attached text exceed 100,000 characters. Shorten the draft or remove a file.";
    }
    return "";
}

// Sending, project preview and the size check must see the same attachments.
async function attachedFilePromptText() {
    const revision = state.attachmentRevision;
    const images = state.pendingImages;
    const files = Array.from(fileInput?.files || []);
    for (const file of files) {
        const warning = documentWarning(file);
        if (warning) return { text: "", warning };
        if (!isDocument(file) && file.size > 1024 * 1024) return { text: "", tooLarge: true };
    }
    const stale = { text: "", warning: "Attachments changed. Check the draft and try again." };
    await Promise.all(images.map(image => image.reading));
    if (revision !== state.attachmentRevision) return stale;
    const warning = composerImageWarning(images);
    if (warning) return { text: "", warning };
    let text = "";
    for (const file of files) {
        try {
            const read = isDocument(file) ? await documentRead(file).result : null;
            const bytes = read ? null : await file.arrayBuffer();
            if (revision !== state.attachmentRevision) return stale;
            if (read?.warning) return { text: "", warning: read.warning };
            const content = read ? read.text : new TextDecoder("utf-8", { fatal: true }).decode(bytes);
            if (/[\x00-\x08\x0e-\x1f\x7f]/.test(content)) {
                return { text: "", warning: `${file.name} contains binary data. Remove it or choose a UTF-8 text file.` };
            }
            text += `\n\n[Attached file: ${file.name}]\n${content}`;
            // Support strips trailing whitespace. Stop reading once even that
            // shorter form of the attachments alone cannot fit.
            if (text.length > 100_000) {
                const over = composerPromptWarning(text.trimEnd());
                if (over) return { text: "", warning: over };
            }
        } catch {
            return { text: "", warning: `Could not read ${file.name}. Remove it or choose a UTF-8 text file.` };
        }
    }
    return { text };
}

// L17: `resend` is a question the router refused (`unsentTurn`), sent again in place of the composer's draft.
async function sendMessage(resend = null) {
    if (approvalBusy) { notifyConsole("Finish or stop the active tool run before sending. Your draft is preserved."); return; }
    // One reply at a time: a second stream would interleave with the first and lose its Stop button.
    if (state.streaming) { notifyConsole("A reply is still being written. Press Stop to end it, or wait for it to finish. Your draft is kept."); return; }
    if (state.preparingMessage) { notifyConsole("A message is being prepared. Wait for it to send. Your draft is kept."); return; }
    // Claim the send before attachment reads, conversation creation or budget requests yield.
    state.preparingMessage = true;
    try {
        await sendPreparedMessage(resend);
    } finally {
        state.preparingMessage = false;
    }
}

async function sendPreparedMessage(resend = null) {
    const draft = promptInput.value;
    const prompt = resend ? resend.text : draft.trim();
    const revision = state.attachmentRevision;
    const support = Boolean(supportFlag?.checked);
    const model = modelSelect.value;
    const node = state.selectedNode;
    const selectedTemplate = templateSelect?.value || "general";
    const project = selectedProjectId;
    function destination() {
        const cid = state.sessionId;
        const conversation = state.conversations?.[cid];
        return { cid, conversation, projectId: conversation?.project_id };
    }
    function changed(target) {
        const sameDraft = draft === promptInput.value && revision === state.attachmentRevision
            && Boolean(supportFlag?.checked) === support;
        const current = destination();
        const sameTarget = current.cid === target.cid && current.conversation === target.conversation
            && current.projectId === target.projectId && selectedProjectId === project
            && (templateSelect?.value || "general") === selectedTemplate
            && modelSelect.value === model && state.selectedNode === node;
        if ((resend || sameDraft) && sameTarget) return false;
        notifyConsole("The draft or destination changed. Review it before sending.");
        return true;
    }
    // A question sent again already holds the text of its file and its support line.
    const original = destination();
    const attached = resend ? { text: "" } : await attachedFilePromptText();
    if (changed(original)) return;
    if (attached.warning) {
        notifyConsole(attached.warning, { failure: true });
        return;
    }
    if (attached.tooLarge) {
        notifyConsole("Attached file is too large (max 1MB for inline include).");
        return;
    }
    const attachedFileText = attached.text;
    const basePrompt = `${prompt}${attachedFileText}`;
    const images = resend ? resend.images : state.pendingImages;
    if (!basePrompt.trim() && images.length === 0) return;
    const effectivePrompt = resend ? prompt : window.DavePrompt.buildDisplayedPrompt(prompt, attachedFileText, support);
    const warning = composerImageWarning(images) || composerPromptWarning(effectivePrompt);
    if (warning) {
        notifyConsole(warning, { failure: true });
        return;
    }

    const pendingConversation = original.conversation;
    if (
        selectedTemplate !== "general"
        && (!pendingConversation || (pendingConversation.messages || []).length === 0)
        && !pendingConversation?.system_prompt
    ) {
        const replaceableId = state.sessionId;
        const createdId = await createConversationFromTemplate(selectedTemplate);
        if (
            createdId
            && replaceableId
            && replaceableId !== createdId
            && state.conversations[replaceableId]
            && (state.conversations[replaceableId].messages || []).length === 0
        ) {
            delete state.conversations[replaceableId];
            renderConversationList();
        }
    } else if (!state.sessionId || !state.conversations[state.sessionId]) {
        console.log("No active conversation, creating a new General conversation");
        await createNewConversation();
    }

    const target = destination();  // preparation may have created the chat
    const { cid, conversation: convo } = target;
    if (!convo) {
        console.error("Failed to get conversation, aborting send");
        return;
    }

    const selectedNodeExists = state.nodes.some((node) => node.id === state.selectedNode);
    const selectedModelExists = Boolean(state.modelMeta[modelSelect.value]);
    if (!selectedNodeExists || !selectedModelExists) {
        notifyConsole("Select a node and one of that node's loaded models before sending.");
        return;
    }

    const selectedMeta = getSelectedModelMeta();
    if (images.length > 0 && selectedMeta && !selectedMeta.vision) {
        const proceed = confirm("Selected model is marked text-only. Send anyway (images may be ignored)?");
        if (!proceed) return;
    }

    // Optional budget check
    try {
        const costRes = await fetch(routerEndpoint("/analytics/costs"), { headers: authHeaders() });
        if (costRes.ok) {
            const costData = await costRes.json();
            if (typeof costData.total_cost === "number" && costData.total_cost > 10) {
                const proceed = confirm(`⚠️ Total cost is $${costData.total_cost.toFixed(2)}. Continue?`);
                if (!proceed) return;
            }
        } else {
            console.warn("Cost analytics unavailable:", costRes.status);
        }
    } catch (e) {
        console.warn("Failed to fetch cost analytics:", e);
    }
    if (changed(target)) return;

    anticipationRecord = window.DaveAnticipation.incrementUsage(
        anticipationRecord,
        "templateCounts",
        templateSelect?.value || "general"
    );
    if (!resend && supportFlag?.checked && selectedProjectId) {
        anticipationRecord = window.DaveAnticipation.incrementUsage(
            anticipationRecord,
            "supportCountsByProject",
            selectedProjectId
        );
    }
    writeAnticipationRecord(anticipationRecord);
    updateAnticipationPreferences();

    if (resend) {
        // The new turn takes the place of the refused one and its error line.
        convo.messages = convo.messages.filter((m) => !resend.messages.includes(m));
    } else {
        promptInput.value = "";
        promptInput.style.height = "auto";
        sessionStorage.removeItem(DRAFT_SESSION_KEY);
        state.lastPredictionUndo = null;
        undoPredictionBtn?.classList.add("hidden");
        clearComposerAttachments();  // the message holds them from here
    }

    const now = Date.now();

    const turn = effectivePrompt ? [{ role: "user", content: effectivePrompt, timestamp: now }] : [];
    images.forEach((img) => turn.push({ role: "user", type: "image", content: img.image_url, timestamp: now }));
    convo.messages.push(...turn);

    state.autoScroll = true;
    renderMessages();

    if (effectivePrompt) showRelevantMemories(effectivePrompt);

    const streamingMsg = { role: "assistant", content: "", isStreaming: true, startedAt: Date.now() };
    convo.messages.push(streamingMsg);

    state.streaming = true;
    state.streamingConversationId = cid;
    state.abortController = new AbortController();
    setStreamingUi(true);
    renderConversationList();
    renderMessages();
    const workingTimer = setInterval(() => renderLiveMessage(streamingMsg, false), 1000);
    let accepted = false;  // the router took the question: its reply stream started
    const answering = getSelectedModelMeta();  // DLQ-58: the model this message goes to, whatever the picker shows later

    try {
        const res = await routerFetch("/chat/stream", {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            signal: state.abortController.signal,
            body: JSON.stringify({
                conversation_id: cid,
                prompt: effectivePrompt,
                max_tokens: 2048,
                temperature: 0.7,
                model: modelSelect.value || undefined,
                node_id: state.selectedNode || undefined,
                node_policy: nodeAutoEnabled() ? "auto" : undefined,
                think: thinkField(getSelectedModelMeta()),  // DLQ-33: the Thinking control's choice, or nothing
                project_id: convo.project_id ?? undefined,
                images: images.map(i => i.image_url)
            })
        });

        // Remove image-only placeholder messages from convo (optional)
        convo.messages = convo.messages.filter(m => m.type !== "image" || m.role !== "user" || m.content);

        if (!res.ok) {
            throw new Error(httpErrorMessage(res.status, await res.text()));
        }
        accepted = true;
        // DLQ-55: the answer's first bytes say where the router keeps the question. An attached image
        // is no message of its own there, so only the question's text takes the place.
        const place = Number(res.headers.get("X-Dave-Message-Index") ?? NaN);
        if (effectivePrompt && Number.isInteger(place) && place >= 0) turn[0].routerIndex = place;

        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let sawNotice = false;

        streamLoop: while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            buffer += decoder.decode(value, { stream: true });

            let newlineIndex;
            while ((newlineIndex = buffer.indexOf("\n")) !== -1) {
                const line = buffer.slice(0, newlineIndex).trimEnd();
                buffer = buffer.slice(newlineIndex + 1);

                if (!line.startsWith("data: ")) continue;

                let data;
                try {
                    data = JSON.parse(line.slice(6));
                } catch (error) {
                    console.warn("Ignoring malformed SSE event:", error);
                    continue;
                }
                // DLQ-73: the chat changed meanwhile, so the router kept none of this reply.
                if (data.reason === "not_kept") streamingMsg.notKept = true;
                if (data.error) throw new Error(streamErrorText(data, answering));

                if (data.status) {
                    streamingMsg.statusText = streamStatusText(data);
                    renderLiveMessage(streamingMsg);
                    continue;
                }

                if (data.stats) {
                    streamingMsg.stats = data.stats;
                    continue;
                }

                if (data.sources) {
                    streamingMsg.sources = data.sources;
                    continue;
                }

                if (data.notice) {
                    // The model replied with only a tool call and the router saved no reply:
                    // show the router's notice (plain text) instead of a blank assistant bubble.
                    streamingMsg.role = "system";
                    streamingMsg.content = String(data.notice);
                    streamingMsg.isStreaming = false;
                    sawNotice = true;
                    renderMessages();
                    continue;
                }

                if (data.token && !data.done) {
                    streamingMsg.content += data.token;
                    renderLiveMessage(streamingMsg);
                }

                if (data.done) {
                    streamingMsg.isStreaming = false;
                    // A reload would replace the local notice with server history, which has no reply to show.
                    if (!sawNotice && convo.title === "New Conversation") {
                        // The reader may have opened another chat meanwhile: reload the one that replied.
                        await loadConversationHistory(cid);
                        // Server history has no client-only stats: carry them over to the reloaded reply.
                        const reloaded = state.conversations[cid]?.messages || [];
                        const reply = reloaded[reloaded.length - 1];
                        if (streamingMsg.stats && reply && reply.role === "assistant") {
                            reply.stats = streamingMsg.stats;
                        }
                    }
                    if (!readerCanSee(cid)) markConversationUnread(cid);
                    renderMessages();
                    notifyInBackground("reply", cid, `reply:${cid}:${streamingMsg.startedAt || Date.now()}`);
                    break streamLoop;
                }
            }
        }
    } catch (err) {
        if (err.name === "AbortError") {
            console.log("🛑 Streaming stopped by user");
            // DLQ-24: with no visible text there is no reply to keep, and the router saved none.
            if (!endReplyStopped(streamingMsg)) convo.messages = convo.messages.filter((m) => m !== streamingMsg);
        } else {
            console.error("Chat error:", err);
            endReplyWithError(streamingMsg, err.message);
            // A message the router refused or never received is not in its copy of the chat.
            // L17: it stays in the chat with its images, and offers Send again and Edit.
            if (!accepted) turn.forEach((m) => { m.unsent = true; });
        }
        streamingMsg.isStreaming = false;
        renderMessages();
    } finally {
        clearInterval(workingTimer);
        state.streaming = false;
        state.streamingConversationId = null;
        state.abortController = null;
        setStreamingUi(false);
        // The reply's last render ran while streaming was still set, which hides Edit, Regenerate
        // and Continue; draw the chat once more now that it has ended.
        if (state.sessionId === cid) renderMessages();
        renderConversationList();
        renderPredictions();
        schedulePromptSizeCheck();  // a draft typed meanwhile now follows a longer history
        if (accepted) {
            refreshConversationTitle(cid);  // the router saved the message, and its title
            refreshModelMemory(cid);
        }
    }
}

function clearComposerAttachments() {
    state.attachmentRevision = (state.attachmentRevision || 0) + 1;
    state.attachmentWarning = "";
    state.pendingFiles = [];
    state.pendingImages = [];
    imageStatus.textContent = "";
    imageInput.value = "";
    if (fileInput) {
        fileInput.value = "";
        if (fileStatus) fileStatus.textContent = "";
    }
    if (audioStatus) audioStatus.textContent = "";
    schedulePromptSizeCheck();
}

// L17: the refused message at `index` as it was sent: its text, its images, and every bubble it left
// in the chat, the error line under it included. Two refused messages in a row stay apart, because
// each has its own error line.
function unsentTurn(messages, index) {
    if (!messages[index]?.unsent) return null;
    let start = index;
    let end = index;
    while (messages[start - 1]?.unsent) start -= 1;
    while (messages[end + 1]?.unsent) end += 1;
    const parts = messages.slice(start, end + 1);
    const error = messages[end + 1]?.role === "error" ? [messages[end + 1]] : [];
    return {
        text: parts.find((m) => m.type !== "image")?.content || "",
        images: parts.filter((m) => m.type === "image").map((m) => ({ image_url: m.content })),
        messages: [...parts, ...error],
    };
}

// Send again: the same message goes out once more, and the composer's draft is not touched.
async function resendQuestion(index) {
    const turn = unsentTurn(currentConversation()?.messages || [], index);
    if (turn) await sendMessage(turn);
}

// Edit on a refused message: the router holds no copy to fork, so the message goes back into the composer.
function editUnsentQuestion(index) {
    const convo = currentConversation();
    const turn = unsentTurn(convo?.messages || [], index);
    if (!turn || state.streaming || state.preparingMessage) return;
    if (promptInput.value.trim() || state.pendingImages.length || state.pendingFiles?.length) {
        notifyConsole("Your draft is still in the composer. Send or clear it before editing this message.");
        return;
    }
    convo.messages = convo.messages.filter((m) => !turn.messages.includes(m));
    state.pendingImages = turn.images;
    promptInput.value = turn.text;
    composerAttachmentsChanged();
    resizeComposer();
    persistSessionDraft();
    renderMessages();
    promptInput.focus();
}

// DLQ-25: the router titles a chat when it saves the first message, whatever happens to the reply.
// Only a complete reply reloads the history, so the other endings ask for the title alone: a
// reload would drop what only this window holds (a notice, an error line, a reply's stats).
// Never awaited by a send, so a slow router cannot hold the composer; a title it cannot fetch
// arrives with the next history load.
async function refreshConversationTitle(cid) {
    if (state.conversations[cid]?.title !== "New Conversation") return;
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}`), { headers: authHeaders() });
        if (!res.ok) return;
        const { title } = await res.json();
        const convo = state.conversations[cid];
        if (!convo || !title || title === convo.title) return;
        convo.title = title;
        renderConversationList();
        updateContextStrip();  // the bar above the chat shows the open chat's title too
    } catch (err) {
        console.warn("Could not refresh the chat title:", err);
    }
}

// DLQ-91: a finished send can move the line of a long chat, or bring its first one. Only the line is
// taken from the router's copy, for the reason above, and a new reply gets its place there, because the
// line may stand above it. Never awaited by a send either.
async function refreshModelMemory(cid) {
    if ((state.conversations[cid]?.messages || []).length < 9) return;
    try {
        const res = await fetch(routerEndpoint(`/conversations/${cid}`), { headers: authHeaders() });
        if (!res.ok) return;
        const data = await res.json();
        const convo = state.conversations[cid];
        if (!convo) return;
        const kept = data.messages || [];
        let last = -1;
        for (const message of convo.messages) {
            const next = kept[last + 1];
            if (!Number.isInteger(message.routerIndex) && message.role === "assistant" && !message.isStreaming
                && next?.role === "assistant" && next.content === message.content) message.routerIndex = last + 1;
            if (Number.isInteger(message.routerIndex)) last = message.routerIndex;
        }
        convo.memory = data.memory || null;
        if (state.sessionId === cid) renderMessages();
    } catch (err) {
        console.warn("Could not refresh the memory line:", err);
    }
}

const REDO_LABELS = { regenerate: "Regenerate", continue: "Continue", answer: "Ask again", resend: "Send again" };
const REDO_HINTS = {
    regenerate: "Regenerate this reply with the selected node and model",
    continue: "Continue this incomplete reply",
    answer: "Ask this message again with the selected node and model",
    resend: "Send this message again; the router did not take it",
};

// DLQ-59: the router keeps no attached image, so Regenerate and Continue ask with the text of the
// question alone. How many images came with the question the reply at `index` answers: the image
// bubbles this window holds for it, or the number the router marks it with (`image_count`), which
// is all that is left once the chat is loaded again. Lines that are no chat turn are passed over.
function questionImageCount(messages, index) {
    let bubbles = 0;
    for (let i = index - 1; i >= 0; i -= 1) {
        const m = messages[i];
        if (m.type === "image_ref" || (m.role !== "user" && m.role !== "assistant")) continue;
        if (m.role === "assistant") break;
        if (m.type === "image") { bubbles += 1; continue; }
        return Math.max(bubbles, Number.isInteger(m.image_count) && m.image_count > 0 ? m.image_count : 0);
    }
    return bubbles;
}

// DLQ-59: the words on a redo button. A reply to a question that came with images says before the
// press that they are not sent. Ask again is not offered there, and Send again sends them itself.
function redoWording(mode, images) {
    const label = REDO_LABELS[mode], hint = REDO_HINTS[mode];
    if (!images || (mode !== "regenerate" && mode !== "continue")) return { label, hint };
    const [noun, verb] = images === 1 ? ["image", "is"] : ["images", "are"];
    return {
        label: `${label} without ${noun}`,
        hint: `${hint}. The attached ${noun} ${verb} not kept, so the model gets only the text of your message`,
    };
}

// DLQ-07: which redo actions the message at `index` offers. Only the last chat turn has any. A
// finished reply can be regenerated; Continue also needs it to be incomplete.
// DLQ-24: a question left without a reply can be asked again. It must be plain text, because
// attached images are not kept to send again; one the router holds, because a message it refused
// (`unsent`) offers Send again instead (L17); and not a tool run's question (`toolTurn`), which recovers through that run's actions.
// DLQ-59: a question the router marks as sent with images (`image_count`) is no plain text either.
// In the window that sent it the image bubble is the last turn; after a reload only the mark tells.
function redoActions(messages, index, streaming, toolTurn = false) {
    if (streaming) return [];
    const isTurn = (m) => (m.role === "user" || m.role === "assistant") && m.type !== "image_ref";
    let last = -1;
    messages.forEach((m, i) => { if (isTurn(m)) last = i; });
    const m = messages[index];
    if (index !== last || !m || m.isStreaming || m.notKept) return [];  // DLQ-73: not the router's
    if (m.role === "user") {
        if (toolTurn) return [];
        if (m.unsent) return ["resend"];
        const plainText = !m.type && typeof m.content === "string" && m.content.trim() !== "" && !m.image_count;
        return plainText ? ["answer"] : [];
    }
    return m.incomplete ? ["regenerate", "continue"] : ["regenerate"];
}

// DLQ-19: any of your own past messages can be edited; images and messages still being written cannot.
// DLQ-55: Edit names a message by the place the router keeps it at (`routerIndex`). An attached image
// is no message of its own in the router's copy, so it offers no Edit. A question with no place (Stop
// came before the router's answer) keeps Edit, and the press asks the router for it. A tool run's
// question with no place offers none (`toolTurn`): the router keeps it only when the run is recorded,
// and the chat is loaded again then. A message the router refused (`unsent`) keeps its own Edit, which
// moves it back to the message box (L17).
function canEditMessage(m, streaming, toolTurn = false) {
    const text = !streaming && Boolean(m) && m.role === "user" && m.type !== "image_ref" && !m.isStreaming
        && typeof m.content === "string" && m.content.trim() !== "";
    if (!text) return false;
    if (m.unsent) return true;
    return m.type !== "image" && (Number.isInteger(m.routerIndex) || !toolTurn);
}

// DLQ-19: Edit forks a copy of the chat up to that message, opens it, and puts the message in the
// composer to change and send. The original chat is never changed.
// DLQ-55: the request names the message by its place in the router's copy and carries its text, which
// the router checks; with no place it carries the text alone, which names the chat's last turn. If
// the router keeps the chat differently, it refuses with 409 and the chat is loaded again. A question
// this window had no place for is then looked up in the fresh copy and tried once more by its place. A
// place this window was told is not tried again: the chat changed in another window, so the reader
// sees it first and presses Edit once more. If the fresh copy holds no such question (the router never
// took it, or the chat was cleared elsewhere), the words stay as a message that was not sent (L17).
async function editAndResend(m) {
    const cid = state.sessionId;
    if (!cid || state.streaming || state.preparingMessage) return;
    const fork = (place) => fetch(routerEndpoint(`/conversations/${encodeURIComponent(cid)}/fork`), {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ message_index: Number.isInteger(place) ? place : undefined, content: m.content }),
    });
    try {
        const placed = Number.isInteger(m.routerIndex);
        let res = await fork(m.routerIndex);
        if (res.status === 409) {
            // A question with no place can only sit after the last place this window was told of.
            const shown = state.conversations[cid]?.messages || [];
            const told = placed ? -1 : shown.slice(0, Math.max(0, shown.indexOf(m)))
                .reduce((last, other) => (Number.isInteger(other.routerIndex) ? Math.max(last, other.routerIndex) : last), -1);
            if (!(await loadConversationHistory(cid))) throw new Error("this chat changed, and it could not be loaded again.");
            const kept = state.conversations[cid].messages;
            const found = kept.findIndex((other, place) => place > told && other.role === "user" && other.type !== "image_ref" && other.content === m.content);
            if (found < 0) kept.push({ role: "user", content: m.content, timestamp: m.timestamp, unsent: true });
            if (state.sessionId === cid) renderMessages();
            if (found < 0) {
                notifyConsole("Edit could not start, because the router does not hold this message. It stays here as not sent: press Send again, or Edit to change it first.", { failure: true });
                return;
            }
            if (placed || (res = await fork(found)).status === 409) {
                notifyConsole("Edit could not start, because this chat changed since it was loaded here. It is loaded again now. Press Edit once more.", { failure: true });
                return;
            }
        }
        if (!res.ok) throw new Error(httpErrorMessage(res.status, await res.text()));
        const data = await res.json();
        const now = new Date().toISOString();
        state.conversations[data.conversation_id] = {
            title: data.title, messages: withRouterPlaces(data.messages), memory: data.memory || null, created_at: now, updated_at: now,
            project_id: data.project_id || null, system_prompt: data.system_prompt || "",
        };
        await switchConversation(data.conversation_id);
        promptInput.value = data.draft || "";
        resizeComposer();
        persistSessionDraft();
        promptInput.focus();
        notifyConsole("Editing in a copy of this chat. The original is unchanged.");
    } catch (err) {
        notifyConsole(`Edit failed: ${err.message}`, { failure: true });
    }
}

// Redo asks the model and node that wrote the reply while that node still lists the model,
// and otherwise the current selection. `listed` holds the origin node's model ids, or null.
function chooseRedoTarget(origin, nodes, listed, selected) {
    const usable = origin && typeof origin.model === "string" && typeof origin.node_id === "string"
        && (nodes || []).some((node) => node.id === origin.node_id)
        && Array.isArray(listed) && listed.includes(origin.model);
    return usable ? { node_id: origin.node_id, model: origin.model, original: true }
        : { node_id: selected.node_id, model: selected.model, original: false };
}

// DLQ-33: `meta` is the answering model's own entry, so the redo carries that model's thinking choice.
async function redoTarget(previous) {
    const selected = { node_id: state.selectedNode || undefined, model: modelSelect.value || undefined };
    const origin = previous?.origin;
    if (!origin || !state.nodes.some((node) => node.id === origin.node_id)) {
        return { ...chooseRedoTarget(null, state.nodes, null, selected), meta: getSelectedModelMeta() };
    }
    let listed = null;
    try {
        const res = await fetch(routerEndpoint(`/nodes/${encodeURIComponent(origin.node_id)}/models`), { headers: authHeaders() });
        if (res.ok) listed = ((await res.json()).models || []).map((m) => normalizeModelMeta(m)).filter(Boolean);
    } catch { /* fall back to the current selection */ }
    const target = chooseRedoTarget(origin, state.nodes, listed && listed.map((meta) => meta.id), selected);
    return { ...target, meta: target.original ? listed.find((meta) => meta.id === target.model) : getSelectedModelMeta() };
}

// DLQ-07: stream a new version of the last reply from /chat/redo. The saved reply stays until the
// router replaces it, so the draft is shown below it and the router's copy is reloaded at the end.
// DLQ-24: Ask again (`answer`) streams the first reply to a question that has none.
async function redoReply(mode) {
    const cid = state.sessionId;
    const convo = currentConversation();
    if (!convo || state.streaming || state.preparingMessage) return;
    // A redo is a reply like any other, so it waits for a live tool run as Send does.
    if (approvalBusy) { notifyConsole("Finish or stop the active tool run first."); return; }
    // Ask again has no earlier reply to take its model from: it uses the selection, as Send does.
    const previous = mode === "answer" ? null
        : convo.messages.filter(m => m.role === "assistant" && m.type !== "image_ref").pop();
    const draft = {
        role: "assistant", isStreaming: true, startedAt: Date.now(),
        content: mode === "continue" ? String(previous?.content || "") : "",
    };
    convo.messages.push(draft);
    state.streaming = true;
    state.streamingConversationId = cid;
    state.abortController = new AbortController();
    setStreamingUi(true);
    state.autoScroll = true;
    renderMessages();
    let failure = null;
    let replaced = false;
    let stopped = false;
    try {
        const target = await redoTarget(previous);
        if (!target.node_id || !target.model) throw new Error("Select a node and one of that node's loaded models first.");
        if (!target.original && previous?.origin) notifyConsole(`${previous.origin.model} is no longer listed, so this uses the selected model.`);
        const res = await routerFetch("/chat/redo", {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            signal: state.abortController.signal,
            body: JSON.stringify({
                conversation_id: cid, mode,
                node_id: target.node_id,
                model: target.model,
                think: thinkField(target.meta),
            }),
        });
        if (!res.ok) throw new Error(httpErrorMessage(res.status, await res.text()));
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        read: while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const blocks = buffer.split("\n\n");
            buffer = blocks.pop();
            for (const block of blocks) {
                if (!block.startsWith("data: ")) continue;
                let data;
                try { data = JSON.parse(block.slice(6)); } catch { continue; }
                if (data.status) { draft.statusText = streamStatusText(data); renderLiveMessage(draft); continue; }
                // DLQ-113: as after a first send, the chat changed meanwhile and the router kept none of it.
                if (data.reason === "not_kept") draft.notKept = true;
                if (data.error) { failure = streamErrorText(data, target.meta); continue; }
                if (data.notice) { failure = String(data.notice); continue; }
                if (data.token) { draft.content += data.token; renderLiveMessage(draft); }
                if (data.done) { replaced = !failure; break read; }
            }
        }
    } catch (err) {
        stopped = err.name === "AbortError";
        failure = stopped ? "Stopped. The earlier reply was kept." : err.message;
    } finally {
        state.streaming = false;
        state.streamingConversationId = null;
        state.abortController = null;
        setStreamingUi(false);
    }
    if (replaced) {
        await loadConversationHistory(cid);
    } else if (mode === "answer") {
        // A first reply ends the way a sent message's does, which is also how the router saves it:
        // text shown before a Stop or an error stays, marked incomplete, and with none no reply is left.
        draft.isStreaming = false;
        if (!stopped) endReplyWithError(draft, failure || "no reply");
        else if (!endReplyStopped(draft)) convo.messages = convo.messages.filter((m) => m !== draft);
    } else {
        convo.messages = convo.messages.filter((m) => m !== draft);
        convo.messages.push({ role: "system", content: `${REDO_LABELS[mode]} did not finish: ${failure || "no reply"}` });
    }
    renderMessages();
    // DLQ-25: a reply the router saved can title a chat left untitled. A reload brought the title
    // with it; a partial reply kept without a reload needs it fetched.
    renderConversationList();
    refreshConversationTitle(cid);
    if (!replaced) refreshModelMemory(cid);  // the reload above brought it otherwise
}

// DLQ-129: a request that reaches no router fails with the browser's own words, such as "Failed to
// fetch". This says it in the app's words. Stop keeps its own error, and a router that answered, with
// whatever status, is worded by the caller. The image dialog asks through it too (DLQ-78).
async function routerFetch(path, options) {
    try {
        return await fetch(routerEndpoint(path), options);
    } catch (error) {
        if (error.name === "AbortError") throw error;
        throw new Error("The router cannot be reached. Check that it is running, then try again.");
    }
}

// DLQ-05: a refused send shows a plain sentence, never a raw JSON body.
function httpErrorMessage(status, bodyText) {
    let detail = "";
    try {
        const parsed = JSON.parse(bodyText);
        if (typeof parsed?.detail === "string") detail = parsed.detail;
    } catch {
        detail = String(bodyText || "").trim();
        if (detail.startsWith("<") || detail.length > 200) detail = "";
    }
    if (status === 401) return "The API key was not accepted. Enter it again.";
    if (status === 413) return "This message is too large for the model's context window. Shorten it or start a new chat.";
    // DLQ-74: most 422 answers carry one sentence that says what to change. A list of field errors, a
    // long text and anything that looks like markup or JSON keep the fixed line.
    if (status === 422) {
        const sentence = detail.trim() && detail.length <= 200 && !/^\s*[<{[]/.test(detail);
        return sentence ? detail : "The request was not valid. Reload the app and try again.";
    }
    if (status === 429) return "Too many messages in a short time. Wait a moment, then send again.";
    if (detail) return detail;
    if (status >= 500) return `The router hit an error (${status}). Try again; if it repeats, check the router log.`;
    return `The router refused the message (${status}).`;
}

// DLQ-58: the words for a stream's error event. A reply that used its whole output limit before any
// answer comes with the router's sentence for clients that set request fields (thinking, max_tokens).
// The app sets no limit, so the reader is told of a step this page offers instead: the Thinking control,
// for each setting the router lists as lower than the one the reply used (`lower_thinking`) and the
// control offers, while the control shows the model that answered (`meta`). With none, the plain fact.
// Every other error is the router's own text.
const OUTPUT_LIMIT_REACHED = "The reply reached its length limit before the model gave an answer.";
function streamErrorText(data, meta) {
    if (data.reason !== "output_limit") return String(data.error);
    const lower = Array.isArray(data.lower_thinking) ? data.lower_thinking : [];
    const offered = meta && meta.id === modelSelect.value ? thinkingValues(meta).filter((value) => lower.includes(value)) : [];
    if (!offered.length) return OUTPUT_LIMIT_REACHED;
    return "The model used its whole reply length for thinking and gave no answer. "
        + `Press Model beside the message box, set Thinking to ${offered.map(thinkingLabel).join(" or ")}, then try again.`;
}

// A reply the model stopped mid-way keeps its text, marked incomplete, as the router saves it;
// a failure before any text replaces the bubble with the error.
function endReplyWithError(msg, errorText) {
    if (String(msg.content || "").trim()) {
        if (!msg.notKept) msg.incomplete = true;  // DLQ-73: there is no copy to continue
        msg.error = errorText;
    } else {
        msg.content = `❌ Error: ${errorText}`;
        msg.role = "error";
    }
}

// DLQ-01: Stop keeps the text shown so far, marked the way the router saves it, so a reload
// shows the same reply. DLQ-24: it returns false when there is no visible text, so no reply to keep.
const STREAM_STOPPED = "Stopped before the reply finished";
function endReplyStopped(msg) {
    msg.role = "assistant";
    if (!String(msg.content || "").trim()) return false;
    msg.incomplete = true;
    msg.error = STREAM_STOPPED;
    return true;
}

// The tool activity shown under the question at `index` when it started a tool run: the live run,
// one that has just finished, or the saved summary. Null for a plain chat question.
function toolRunView(convo, index, m) {
    if (liveTurn?.conversationId === state.sessionId && liveTurn.index === index
        && liveTurn.prompt === m.content) return runLedger;
    // A finished run stays visible even when the router saved no activity for it.
    const turn = inlineRuns.get(JSON.stringify([state.sessionId, index]));
    if (turn && turn.prompt === m.content) return turn.details;
    return convo.toolActivity?.[index] ? savedActivity(convo.toolActivity[index], m.content) : null;
}

function incompleteNotice(m) {
    const notice = document.createElement("div");
    notice.className = "message-incomplete";
    notice.setAttribute("role", "note");
    notice.textContent = `Incomplete reply: ${m.error || "the model stopped before finishing."}`;
    return notice;
}

// DLQ-73: the text stays on screen, with the router's sentence that it was not kept.
function notKeptNotice(m) {
    const notice = document.createElement("div");
    notice.className = "message-incomplete";
    notice.setAttribute("role", "note");
    notice.textContent = m.error;
    return notice;
}

// The composer's Send button stops the reply while one streams; say so.
function setStreamingUi(streaming) {
    sendBtn.textContent = streaming ? "Stop" : "Send";
    sendBtn.classList.toggle("is-stop", streaming);
    sendBtn.setAttribute("aria-label", streaming ? "Stop the reply" : "Send message");
    responseBox.setAttribute("aria-busy", String(streaming));
}

function renderEmptyChatState() {
    const empty = uiElement("section", "empty-chat");
    const logo = uiElement("div", "empty-logo");
    const mark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    mark.setAttribute("aria-hidden", "true");
    const markUse = document.createElementNS("http://www.w3.org/2000/svg", "use");
    markUse.setAttribute("href", "brand.svg#davellm-mark");
    mark.append(markUse); logo.append(mark);
    const detail = uiElement("p"); detail.id = "emptyRuntime";
    empty.append(logo, uiElement("h3", "", "What would you like to do?"), detail);
    responseBox.appendChild(empty);
}

// DL-UX-01: the router's stream status events, shown in the reply bubble until the first token.
const STREAM_STATUS_TEXT = {
    summarizing: "Summarizing the earlier messages of this long chat first…",  // DLQ-91
    waiting: "Waiting for the model (loading it and reading your message)…",
    thinking: "Thinking…",
};

// The waiting status can carry routing hints: whether the model is already in memory (DL-ROUTE-03),
// whether the node is busy with other replies (DL-ROUTE-04), and a prompt over the node's limit (DL-ROUTE-02).
function streamStatusText(data) {
    let text = STREAM_STATUS_TEXT[data.status] || "";
    if (data.status !== "waiting") return text;
    const picked = autoNodeNote(data.node_id);
    if (picked) return `${picked} ${streamStatusText({ ...data, node_id: undefined })}`;
    if (data.model_loaded === false) text = "Loading the model into memory, then reading your message…";
    else if (data.model_loaded === true) text = "Reading your message…";
    if (Number.isInteger(data.others_in_flight) && data.others_in_flight > 0) {
        const others = data.others_in_flight === 1 ? "1 other reply" : `${data.others_in_flight} other replies`;
        text = `This node is also busy with ${others}, so yours may wait. ${text}`;
    }
    if (Number.isFinite(data.prompt_tokens) && Number.isFinite(data.prompt_token_limit)) {
        const size = (n) => Math.round(n).toLocaleString("en-US");
        text += ` This prompt is about ${size(data.prompt_tokens)} tokens and this node reads about `
            + `${size(data.prompt_token_limit)} in reasonable time, so the reply may take several minutes.`;
    }
    return text;
}

// DLQ-17: Auto node is an explicit opt-in kept in this browser; manual selection is the default.
const NODE_AUTO_KEY = "dave_node_auto";

function nodeAutoEnabled() {
    try { return localStorage.getItem(NODE_AUTO_KEY) === "on"; } catch { return false; }
}

function setNodeAuto(enabled) {
    try { localStorage.setItem(NODE_AUTO_KEY, enabled ? "on" : "off"); } catch { /* keep the default */ }
}

function autoNodeNote(nodeId) {
    if (typeof nodeId !== "string" || !nodeId) return "";
    const node = (state.nodes || []).find((item) => item.id === nodeId);
    return `Auto picked ${node?.name || nodeId}.`;
}

// DL-ROUTE-05: size the draft before it is sent, with the same assembly the stream uses.
function renderPromptSize(report) {
    if (!promptSizeHint) return;
    const node = state.nodes.find((item) => item.id === report?.node_id);
    const view = promptSizeText(report, node?.name);
    promptSizeHint.classList.toggle("hidden", !view);
    promptSizeHint.classList.toggle("is-over", Boolean(view?.over));
    promptSizeHint.textContent = view ? view.text : "";
    promptSizeHint.title = view ? view.title : "";
}

function schedulePromptSizeCheck() {
    clearTimeout(promptSizeTimer);
    promptSizeAbort?.abort();
    promptSizeSeq += 1;
    if (!promptInput.value.trim() && !state.pendingFiles?.length && !state.pendingImages?.length) {
        renderPromptSize(null);
        return;
    }
    promptSizeTimer = setTimeout(runPromptSizeCheck, PROMPT_SIZE_DEBOUNCE_MS);
}

async function runPromptSizeCheck() {
    const seq = ++promptSizeSeq;
    const prompt = promptInput.value.trim();
    if ((!prompt && !state.pendingFiles?.length && !state.pendingImages?.length)
        || !state.selectedNode || !modelSelect.value || !state.modelMeta[modelSelect.value]) {
        renderPromptSize(null);
        return;
    }
    const abort = new AbortController();
    promptSizeAbort = abort;
    try {
        const attached = await attachedFilePromptText();
        if (abort.signal.aborted) return;
        if (attached.warning || attached.tooLarge) {
            if (seq === promptSizeSeq) renderPromptSize(null);
            return;
        }
        const draft = window.DavePrompt.buildDisplayedPrompt(prompt, attached.text, Boolean(supportFlag?.checked));
        if (composerPromptWarning(draft)) {
            if (seq === promptSizeSeq) renderPromptSize(null);
            return;
        }
        const response = await fetch(routerEndpoint("/chat/size-check"), {
            method: "POST",
            headers: authHeaders({ "Content-Type": "application/json" }),
            signal: abort.signal,
            body: JSON.stringify({
                conversation_id: state.sessionId || null,
                prompt: draft,
                node_id: state.selectedNode,
                model: modelSelect.value,
                project_id: currentConversation()?.project_id ?? null,
                max_tokens: 2048,
            }),
        });
        const report = response.ok ? await response.json() : null;
        if (seq === promptSizeSeq) renderPromptSize(report);
    } catch (error) {
        if (error.name !== "AbortError" && seq === promptSizeSeq) renderPromptSize(null);
    } finally {
        if (promptSizeAbort === abort) promptSizeAbort = null;
    }
}

// DLQ-11: the project context a reply used, by name only, folded away by default.
function replySourcesView(sources) {
    if (!sources) return null;
    const lines = [];
    if (sources.brain_revision) lines.push(`BRAIN revision ${sources.brain_revision}`);
    for (const name of sources.files || []) lines.push(`File: ${name}`);
    for (const title of sources.artifacts || []) lines.push(`Artifact: ${title}`);
    if (!lines.length) return null;
    const details = document.createElement("details");
    details.className = "message-sources";
    const summary = document.createElement("summary");
    summary.textContent = `Sources (${lines.length})`;
    const list = document.createElement("ul");
    for (const text of lines) {
        const item = document.createElement("li");
        item.textContent = text;
        list.appendChild(item);
    }
    details.append(summary, list);
    return details;
}

// SHOT-1: opening or closing Sources changes the height of the chat without a scroll event. On the
// last reply a reader at the end stays at the end, so the reply's actions stay in view. On an older
// one the reader is reading there: nothing moves, and whether they are at the end is read anew.
function sourcesToggled(reply) {
    if ([...responseBox.querySelectorAll(".message-assistant")].at(-1) === reply) { followLatest(); return; }
    state.autoScroll = distanceFromBottom() <= FOLLOW_THRESHOLD_PX;
    updateScrollBottomButton();
}

function formatReplyStats(stats) {
    const parts = [];
    if (Number.isFinite(stats.gen_tps)) parts.push(`${stats.gen_tps.toFixed(1)} tok/s`);
    if (Number.isFinite(stats.ttft_s)) parts.push(`first token ${stats.ttft_s.toFixed(1)} s`);
    if (Number.isFinite(stats.gen_tokens)) parts.push(`${stats.gen_tokens} tokens`);
    if (Number.isFinite(stats.load_s) && stats.load_s >= 1) parts.push(`model load ${stats.load_s.toFixed(1)} s`);
    return parts.join(" · ");
}

// A streaming reply redraws only its own bubble (renderLiveMessage), so the rest of the chat keeps
// its text selection and the reader's scroll position between tokens.
const liveMessageViews = new WeakMap();
// DLQ-10: one object URL per library image for the life of the page.
const chatImageUrls = new Map();

function fillMessageContent(contentSpan, m) {
    contentSpan.replaceChildren();

    const renderImage = (src) => {
        const img = document.createElement("img");
        img.src = src;
        img.alt = "uploaded image";
        img.style.maxWidth = "220px";
        img.style.maxHeight = "220px";
        img.style.display = "block";
        img.style.marginTop = "6px";
        img.style.borderRadius = "6px";
        contentSpan.appendChild(img);
    };

    const imageRef = window.DaveImageTools?.chatImageRef(m);
    if (imageRef) {
        // DLQ-10: fetch with the API key, then show it from a local object URL.
        const missing = () => {
            const note = document.createElement("span");
            note.className = "message-status";
            note.textContent = imageRef.missingText;
            contentSpan.replaceChildren(note);
        };
        if (!imageRef.path) {
            missing();
        } else {
            if (!chatImageUrls.has(imageRef.path)) {
                chatImageUrls.set(imageRef.path, fetch(routerEndpoint(imageRef.path), { headers: authHeaders() })
                    .then(res => (res.ok ? res.blob() : Promise.reject(new Error("missing"))))
                    .then(blob => URL.createObjectURL(blob))
                    .catch(error => { chatImageUrls.delete(imageRef.path); throw error; }));
            }
            chatImageUrls.get(imageRef.path)
                .then(url => { contentSpan.replaceChildren(); renderImage(url); })
                .catch(missing);
        }
    } else if (m.type === "image") {
        renderImage(m.content);
    } else if (Array.isArray(m.content)) {
        m.content.forEach((part) => {
            if (part.type === "text") {
                contentSpan.appendChild(document.createTextNode(part.text || ""));
            } else if (part.type === "image_url" && part.image_url && part.image_url.url) {
                renderImage(part.image_url.url);
            }
        });
    } else if (typeof m.content === "string" && m.content.startsWith("data:image")) {
        renderImage(m.content);
    } else if (m.role === "assistant" && !m.isStreaming && !String(m.content || "").trim()) {
        // DLQ-112: older routers saved a reply the model ended without a word. No model reads it any more.
        contentSpan.appendChild(uiElement("span", "message-empty-note", "The model returned no text."));
    } else {
        // DLQ-77: the router keeps the number of a question's images and never the images. A question
        // that was only an image is kept as "[image]", and the note stands in its place.
        const kept = m.role === "user" && Number.isInteger(m.image_count) && m.image_count > 0 ? m.image_count : 0;
        if (!kept || m.content !== "[image]") appendMarkdown(contentSpan, m.content);
        if (kept) {
            const note = document.createElement("span");
            note.className = "message-images-note";
            note.textContent = kept === 1 ? "1 image was attached. It was not kept." : `${kept} images were attached. They were not kept.`;
            contentSpan.appendChild(note);
        }
    }

    if (m.isStreaming && !m.content && m.statusText) {
        // DL-UX-01: say what the node is doing until the first token arrives.
        const status = document.createElement("span");
        status.className = "message-status";
        status.setAttribute("role", "status");
        status.textContent = m.statusText;
        contentSpan.appendChild(status);
    }

    if (m.isStreaming) {
        // The cursor sits at the end of the last line of text, not on a line of its own.
        let tail = contentSpan.lastElementChild;
        while (tail && ["UL", "OL", "LI", "BLOCKQUOTE"].includes(tail.tagName) && tail.lastElementChild) tail = tail.lastElementChild;
        const target = tail && ["P", "LI", "H2", "H3", "H4", "H5", "H6"].includes(tail.tagName) ? tail : contentSpan;
        const indicator = uiElement("span", "stream-cursor", "▌");
        indicator.setAttribute("aria-hidden", "true");
        target.appendChild(indicator);
    }
}

function updateWorkingLabel(label, m) {
    const seconds = Math.max(0, Math.floor((Date.now() - (m.startedAt || Date.now())) / 1000));
    label.textContent = `${m.content ? "Writing" : "Working"} · ${seconds} s`;
}

// Animated dots and elapsed time under a reply that is still streaming.
function workingLine(m) {
    const line = uiElement("div", "message-working");
    line.setAttribute("aria-hidden", "true");
    const dots = uiElement("span", "working-dots");
    dots.append(uiElement("span"), uiElement("span"), uiElement("span"));
    const label = uiElement("span", "working-label");
    updateWorkingLabel(label, m);
    line.append(dots, label);
    return line;
}

function renderLiveMessage(message, redrawContent = true) {
    const view = liveMessageViews.get(message);
    if (!view || !view.content.isConnected) return; // its conversation is not on screen
    if (redrawContent) fillMessageContent(view.content, message);
    updateWorkingLabel(view.label, message);
    if (redrawContent) followLatest();
}

// DLQ-91: the router says from which saved message on the next send carries a long chat word for word
// (`memory` of GET /conversations/{id}). The line goes above that message, found by its router place.
function startsModelMemory(convo, message) {
    return Number.isInteger(convo.memory?.from_index) && message.routerIndex === convo.memory.from_index;
}

function memoryLineText(memory) {
    return memory.failed
        ? "The messages above this line could not be summarized last time, so the model may not know them. It tries again with your next message."
        : "The model gets the messages above this line as a short summary, and the ones below it word for word.";
}

function memoryLine(memory) {
    const line = uiElement("div", memory.failed ? "memory-line is-failed" : "memory-line", memoryLineText(memory));
    line.setAttribute("role", "note");
    return line;
}

function renderMessages() {
    const convo = state.conversations[state.sessionId];

    const keptScrollTop = responseBox.scrollTop;
    responseBox.replaceChildren();
    if (liveTurn && liveTurn.conversationId !== state.sessionId && !toolRunClosable) {
        const back = document.createElement("button");
        back.type = "button";
        back.className = "secondary";
        back.textContent = "Return to active tool run";
        const owner = liveTurn.conversationId;
        back.addEventListener("click", () => switchConversation(owner));
        responseBox.appendChild(back);
    }

    if (!convo || !Array.isArray(convo.messages) || convo.messages.length === 0) {
        renderEmptyChatState();
        updateContextStrip();
        if (!state.streaming) renderPredictions();
        updateScrollBottomButton();
        return;
    }

    // Context hygiene: nudge to start fresh on long threads
    if (convo.messages.length > 12) {
        const banner = document.createElement("div");
        banner.className = "info-banner";
        banner.textContent = "Conversation getting long. Consider starting fresh for best context.";
        responseBox.appendChild(banner);
    }

    convo.messages.forEach((m, index) => {
        if (!m || !m.role) return;
        if (startsModelMemory(convo, m)) responseBox.appendChild(memoryLine(convo.memory));

        const msgDiv = document.createElement("div");
        msgDiv.className = `message message-${m.role}`;

        const header = document.createElement("div");
        header.className = "message-header";

        const roleLabel = document.createElement("strong");
        roleLabel.textContent = m.role.toUpperCase() + ": ";
        header.appendChild(roleLabel);

        const messageActions = document.createElement("div");
        messageActions.className = "message-actions";
        const actionStatus = document.createElement("span");
        actionStatus.className = "visually-hidden";
        actionStatus.setAttribute("role", "status");
        actionStatus.setAttribute("aria-live", "polite");

        if (["user", "assistant"].includes(m.role) && !m.isStreaming) {
            const copyButton = document.createElement("button");
            copyButton.type = "button";
            copyButton.className = "message-action";
            setLucideIcon(copyButton, "copy");
            copyButton.append(uiElement("span", "message-action-label", "Copy"));
            copyButton.setAttribute("aria-label", `Copy ${m.role} message raw markdown`);
            copyButton.addEventListener("click", () => copyRawMessage(m, copyButton, actionStatus));
            messageActions.appendChild(copyButton);

            const noteButton = document.createElement("button");
            noteButton.type = "button";
            noteButton.className = "message-action";
            noteButton.textContent = "Add to notepad";
            noteButton.dataset.needsSelection = "";
            noteButton.setAttribute("aria-label", `Append selected text from ${m.role} message to project notepad`);
            noteButton.addEventListener("click", () => appendSelectionToNotepad(msgDiv));
            messageActions.appendChild(noteButton);
        }

        const runView = m.role === "user" ? toolRunView(convo, index, m) : null;
        const redoModes = redoActions(convo.messages, index, state.streaming, Boolean(runView));
        if (canEditMessage(m, state.streaming, Boolean(runView))) {
            const edit = document.createElement("button");
            edit.type = "button";
            edit.className = "message-action";
            setLucideIcon(edit, "pencil");
            edit.append(uiElement("span", "message-action-label", "Edit"));
            edit.setAttribute("aria-label", m.unsent ? "Move this message back to the message box"
                : "Edit this message and send it again in a copy of this chat");
            edit.addEventListener("click", () => (m.unsent ? editUnsentQuestion(index) : editAndResend(m)));
            messageActions.appendChild(edit);
        }

        const redoImages = redoModes.length ? questionImageCount(convo.messages, index) : 0;
        for (const mode of redoModes) {
            const wording = redoWording(mode, redoImages);
            const redo = document.createElement("button");
            redo.type = "button";
            redo.className = "message-action";
            redo.textContent = wording.label;
            redo.setAttribute("aria-label", wording.hint);
            redo.addEventListener("click", () => (mode === "resend" ? resendQuestion(index) : redoReply(mode)));
            messageActions.appendChild(redo);
        }

        if (m.role === "assistant" && !m.isStreaming) {
            const fb = document.createElement("div");
            fb.className = "message-feedback";
            const up = document.createElement("button");
            up.className = "action-icon";
            setLucideIcon(up, "thumbs-up");
            up.title = "Good answer";
            up.setAttribute("aria-label", "Mark answer as good");
            up.onclick = () => sendFeedback(1, m.content || "", m.model);
            const down = document.createElement("button");
            down.className = "action-icon";
            setLucideIcon(down, "thumbs-down");
            down.title = "Bad answer";
            down.setAttribute("aria-label", "Mark answer as bad");
            down.onclick = () => sendFeedback(-1, m.content || "", m.model);
            fb.appendChild(up);
            fb.appendChild(down);
            messageActions.appendChild(fb);
        }

        if (messageActions.childElementCount) {
            messageActions.appendChild(actionStatus);
            header.appendChild(messageActions);
        }

        const contentSpan = document.createElement("div");
        contentSpan.className = "message-content";
        msgDiv.appendChild(contentSpan);
        fillMessageContent(contentSpan, m);

        if (m.isStreaming) {
            const working = workingLine(m);
            msgDiv.appendChild(working);
            liveMessageViews.set(m, { content: contentSpan, label: working.querySelector(".working-label") });
        }

        if (!m.isStreaming && m.incomplete) {
            msgDiv.classList.add("message-is-incomplete");
            msgDiv.appendChild(incompleteNotice(m));
        }

        if (!m.isStreaming && m.notKept) {
            msgDiv.classList.add("message-is-incomplete");
            msgDiv.appendChild(notKeptNotice(m));
        }

        const sourcesView = m.isStreaming ? null : replySourcesView(m.sources);
        if (sourcesView) {
            sourcesView.addEventListener("toggle", () => sourcesToggled(msgDiv));
            msgDiv.appendChild(sourcesView);
        }

        if (!m.isStreaming && m.stats) {
            const stats = document.createElement("div");
            stats.className = "message-stats";
            stats.textContent = formatReplyStats(m.stats);
            msgDiv.appendChild(stats);
        }

        msgDiv.appendChild(header);
        responseBox.appendChild(msgDiv);
        if (runView) responseBox.appendChild(runView);
    });

    // Rebuilding the list must not move a reader who has scrolled up.
    responseBox.scrollTop = state.autoScroll ? responseBox.scrollHeight : keptScrollTop;
    updateScrollBottomButton();
    updateContextStrip();
    if (!state.streaming) renderPredictions();
}

// ---------------------------------------------
// COMPOSER ATTACHMENTS
// ---------------------------------------------
async function readComposerImage(image) {
    try {
        const url = await new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.onerror = reader.onabort = reject;
            reader.readAsDataURL(image.file);
        });
        if (!/^data:image\/[^,]+;base64,./i.test(url)) throw new Error("Empty image");
        image.image_url = url;
        image.warning = composerImageWarning([image]);
    } catch {
        image.warning = `Could not read ${image.file.name}. Remove the image and try again.`;
    }
    if (!state.pendingImages.includes(image)) return;
    if (image.warning) {
        notifyConsole(image.warning, { failure: true });
        renderComposerAttachments();
    } else {
        renderComposerImageStatus();
    }
}

function renderComposerImageStatus() {
    const images = state.pendingImages;
    const count = images.length;
    if (!count) return updateImageSupportNotice();
    if (images.some(image => image.warning)) imageStatus.textContent = "Check attached images";
    else if (images.some(image => !image.image_url)) imageStatus.textContent = "Loading images...";
    else imageStatus.textContent = `${count} image${count === 1 ? "" : "s"} attached`
        + (modelSupportsVision(modelSelect.value) ? "" : " (model may ignore images)");
}

function renderComposerAttachments() {
    const files = state.pendingFiles || [];
    const images = state.pendingImages;
    renderComposerImageStatus();
    fileStatus.replaceChildren();
    const addButton = (name, remove) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "composer-attachment";
        button.textContent = `${name} ×`;
        button.setAttribute("aria-label", `Remove ${name}`);
        button.addEventListener("click", () => {
            remove();
            composerAttachmentsChanged();
            promptInput.focus();
        });
        fileStatus.append(button);
    };
    files.forEach((file, index) => addButton(file.name, () => files.splice(index, 1)));
    images.forEach((image, index) => addButton(image.file?.name || `Image ${index + 1}`, () => images.splice(index, 1)));
    const warning = state.attachmentWarning || images.find(image => image.warning)?.warning;
    const reading = Array.from(fileInput?.files || []).some((file) => documentReads.get(file)?.waiting);
    if (warning || reading) {
        const note = document.createElement("span");
        if (warning) note.className = "attachment-warning";
        note.textContent = warning || "Reading the document...";
        fileStatus.append(note);
    }
}

// Mirror the accumulated text selection into the native picker. The tool router
// and prediction helpers consult its FileList, including after a paste or drop.
function syncComposerFiles() {
    const transfer = new DataTransfer();
    for (const file of state.pendingFiles || []) transfer.items.add(file);
    fileInput.files = transfer.files;
}

function composerAttachmentsChanged() {
    state.attachmentRevision = (state.attachmentRevision || 0) + 1;
    state.attachmentWarning = "";
    syncComposerFiles();
    renderComposerAttachments();
    previewTools();
    renderPredictions();
    schedulePromptSizeCheck();
}

function addComposerAttachments(files) {
    const reject = (message) => {
        state.attachmentWarning = message;
        syncComposerFiles();
        renderComposerAttachments();
        notifyConsole(message, { failure: true });
    };
    const texts = [];
    const images = [];
    // Check the whole selection first. Never silently send a subset of a batch.
    for (const file of files) {
        if (!file) return reject("Could not read that selection. Choose text, PDF or Word files, or images.");
        const warning = documentWarning(file);
        if (warning) return reject(warning);
        if (isDocument(file)) {
            texts.push(file);
        } else if (/^image\//i.test(file.type)) {
            images.push({ file });
        } else if (/^(?:audio|video|font)\/|^application\/(?:zip|gzip|x-7z-compressed|x-rar-compressed)(?:;|$)/i.test(file.type)) {
            return reject(`Cannot attach ${file.name}. Choose text, PDF or Word files, or images.`);
        } else {
            // Many plain files have no MIME type or a generic binary one.
            // Strict UTF-8 decoding in attachedFilePromptText decides those.
            if (file.size > 1024 * 1024) return reject(`${file.name} is too large. Attach text files up to 1 MiB each.`);
            texts.push(file);
        }
    }
    const warning = composerImageWarning([...state.pendingImages, ...images]);
    if (warning) return reject(warning);
    state.pendingFiles = [...(state.pendingFiles || []), ...texts];
    // Reserve each slot before any read finishes. Late results can only update
    // their original entry, never a cleared draft or the next selection.
    state.pendingImages.push(...images);
    for (const image of images) image.reading = readComposerImage(image);
    composerAttachmentsChanged();
    maybePrefillForAttachment(detectAttachmentKind());
    readAttachedDocuments();
}

// A scan or a locked file is named as soon as it is attached, not when the message is sent.
async function readAttachedDocuments() {
    const reads = Array.from(fileInput.files).filter(isDocument).map(documentRead);
    if (!reads.length) return;
    renderComposerAttachments();
    const revision = state.attachmentRevision;
    const results = await Promise.all(reads.map((read) => read.result));
    if (revision === state.attachmentRevision) {
        state.attachmentWarning = results.find((result) => result.warning)?.warning || "";
    }
    renderComposerAttachments();
}

function receiveComposerFiles(event) {
    const transfer = event.clipboardData || event.dataTransfer;
    if (!transfer) return;
    const files = Array.from(transfer.files || []);
    if (!files.length) {
        for (const item of transfer.items || []) {
            if (item.kind === "file") files.push(item.getAsFile());
        }
    }
    if (!files.length) return;  // leave native text paste and drop alone
    event.preventDefault();
    addComposerAttachments(files);
}

function bindComposerAttachments() {
    for (const input of [fileInput, imageInput]) {
        input.addEventListener("change", () => {
            const files = Array.from(input.files);
            input.value = "";
            if (files.length) addComposerAttachments(files);
            else syncComposerFiles();
        });
    }
    promptInput.addEventListener("paste", receiveComposerFiles);
    const area = promptInput.closest(".footer-inputs");
    area.addEventListener("dragover", event => {
        if (Array.from(event.dataTransfer?.types || []).includes("Files")) event.preventDefault();
    });
    area.addEventListener("drop", receiveComposerFiles);
}

bindComposerAttachments();
