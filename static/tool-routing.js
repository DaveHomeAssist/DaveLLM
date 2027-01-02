// Route only the current draft. Never scan history, attachments or tool output for instructions.
globalThis.DaveToolRouting = (() => {
    // DLQ-133: what several rules share. A question for the place of something in code, for secrets left in
    // files, and for a document everybody calls by its role and not by its path.
    const CODE_PLACE = /\bwhere\b.{0,80}\b(?:defined|implemented|declared|in (?:the|my|our|this) (?:code|codebase|repo|repository|source))\b|\b(?:which|what|name the) (?:source )?file\b(?! (?:formats?|types?|systems?|sizes?|extensions?|names?)\b)(?=.{0,80}\b(?:functions?|class|method|code|handles?|defines?|implements?|builds?)\b)/;
    const SECRETS = /\b(?:secrets|api keys?|passwords|credentials)\b.{0,60}\b(?:files?|folder|directory|repo|repository|codebase|source)\b/;
    const NAMED_DOCUMENT = /\b(?:what|which|read|show|check|summarize|find|in)\b.{0,80}?\b(?:the|this|our|my) (?:readme|changelog|release notes)\b(?!\.\w)/;
    const rules = [
        ["cluster.status", /\b(?:which|what|are|list|show)\b.{0,30}\b(?:machines|nodes|computers)\b.{0,30}\b(?:up|online|down|offline|running|reachable|ok|okay|healthy|connected(?! to))\b|\bcluster (?:status|health)\b|\bhow(?:'s| is) the cluster\b/],
        ["calc.eval", /\b\d[\d,.]{0,20}\s{0,2}(?:%|percent) of\s+\$?\d|\b(?:calculate|compute|evaluate|multiply|divide|add up)\b.{0,64}\d|\b\d+(?:\.\d+)?\s*[+*×÷]\s*\d|\b\d+\s+[-/]\s+\d|\b(?:what is|how much is)\s+\d+[-/]\d/],
        ["system.info", /\b(?:system (?:info|specs)|(?:python|os|windows|operating system) version|what (?:os|processor|platform) (?:is|are|am))\b/],
        ["git.status", /\b(?:git status|working tree|uncommitted|unstaged|current branch|(?:not|n't)(?: been| yet)* committed|(?:which|what) files? (?:(?:have|has) )?changed|repo(?:sitory)? status)\b/],
        ["git.log", /\b(?:git log|(?:last|latest|recent|list|show|review|read|previous)(?: \w+){0,3} (?:commits?|pull|changes)|commit history|what changed)\b/],
        ["git.diff", /\b(?:diff|compare (?:commits|revisions|branches)|uncommitted changes|review (?:the )?(?:last|latest) pull)\b|\b[a-f0-9]{7,40}\.{2,3}[a-f0-9]{7,40}\b/],
        ["git.show", /\b(?:git show|(?:show|inspect|review) (?:commit )?[0-9a-f]{7,40})\b/],
        ["file.read_lines", /\b(?:lines? \d+|first \d+ lines|last \d+ lines)\b/],
        ["file.list", /\b(?:names? of|which|what)\b.{0,20}\bfiles?\b.{0,20}\bin\b.{0,40}\b(?:directory|folder)\b|\b(?:list|show|browse|what.s in|what is in)\b.{0,60}\b(?:files|directory|folder|directories|folders)\b/],
        ["secret.scan", SECRETS],
        ["file.search", SECRETS],
        ["file.search", /\b(?:which|what) files?\b.{0,60}\b(?:mentions?|contains?|uses?|says?)\b/],
        ["file.search", CODE_PLACE],
        ["file.read_lines", CODE_PLACE],
        ["file.search", NAMED_DOCUMENT],
        ["file.read", NAMED_DOCUMENT],
        ["file.search", /\b(?:grep|search|find|locate)\b.{0,80}\b(?:codebase|files?|folder|repo|repository|directory|source)\b/],
        ["file.read", /\b(?:read|open|inspect|review|summarize|check|contents of|look at)\b.{0,90}(?:\b(?:file|readme|version)\b|[\\/][\w.-]+|\.\w{1,8}\b)|\bwhat version of davellm\b/],
        ["md.section", /\b(?:read|show|open|summarize|what(?:'s| is) in)\b.{0,60}\bsection (?:of|in|from)\b/],
        ["md.outline", /\b(?:markdown outline|outline of|headings in)\b/],
        ["project.notepad.read", /\b(?:read|show|summarize|check|what(?:'s| is) (?:in|on))\b.{0,30}\bnotepad\b/],
        ["project.brain.read", /\b(?:read|show|recall|check)\b.{0,30}\bproject (?:brain|memory)\b/],
        ["project.artifacts", /\b(?:list|show|which|what)\b.{0,30}\bartifacts\b.{0,30}\bproject\b|\bproject artifacts\b/],
        ["chat.search", /\bwhat did we (?:say|decide|discuss|agree|talk)\b|\b(?:did|have) we (?:ever )?(?:discuss|talk|decide)|\b(?:search|find)\b.{0,40}\b(?:chats|conversations|chat history)\b/],
        ["time.convert", /\bwhat time is it in\b|\b\d{1,2}(?::\d\d)?\s*(?:am|pm)\b.{0,60}\bwhat time\b|\b(?:convert|what time)\b.{0,55}\b(?:utc|gmt|est|edt|pst|pdt|time zone)\b/],
        ["json.validate", /\b(?:validate|check|verify)\b.{0,25}\bjson\b/],
        ["dmx.patch_check", /\b(?:check|validate|verify)\b.{0,30}\bdmx\b/],
        ["web.search", /\b(?:search (?:the )?(?:web|internet|online)|look (?:it )?up online|web search)\b/],
        ["web.read", /\b(?:read|summarize|open|check)\b.{0,60}https?:\/\//],
    ];

    // A draft that asks for the news or a site's top story needs the web although it does not say so. A story or
    // headline of Dave's own work, or one to be written, is no such request.
    const news = /\b(?:top|main|lead|latest|breaking|biggest|today.s|current) (?:news|headlines?|story|stories)\b|\bnews (?:today|right now|about|on)\b|\bin the news\b|\bheadlines? (?:today|right now|on|at|from)\b/;
    const notNews = /\b(?:write|draft|compose|rewrite|invent|backlog|sprint|codebase|notepad)\b|\b(?:this|the|my|our) (?:projects?|repo|repository|tickets?|files?|folder|chats?|conversations?)\b/;
    // DLQ-133: what changes from day to day, which a model cannot know: the weather, a price now, the newest
    // release. It counts only when nothing at home fits, and never for Dave's own work.
    const current = /\b(?:weather|forecast) (?:in|for|at|like|today|tonight|tomorrow|this week)\b|\b(?:what|how)(?:'s| is) the weather\b|\bwill it (?:rain|snow)\b|\bwho (?:won|is winning)\b.{0,60}\b(?:last night|yesterday|today|tonight|right now)\b|\bwho is\b.{0,60}\b(?:right now|currently)\b|\b(?:how much (?:does|do|is|are)|(?:price|cost) of)\b.{0,80}\b(?:right now|now|today|currently|these days)\b|\b(?:latest|newest|most recent) (?:[\w.+-]+ ){1,5}(?:release|version|update|firmware|driver)\b|\b(?:latest|newest|most recent) (?:release|version|firmware|driver) (?:of|for)\b/;
    const ownWork = /\bdavellm\b|\b(?:release notes|changelog|readme)\b|\b(?:release|version|update|firmware|driver) (?:of|to) (?:this|the|my|our|your)\b|\b(?:this|my|our|your) (?:\w+ )?(?:release|version|update)\b/;
    const siteName = /\b[a-z0-9-]+\.(?:com|org|net|gov|edu|news|tv|co\.uk)\b/;

    // DLQ-15 (DL-TOOLUX-02 option B): the read-only pack sends these on every request, when installed.
    const READ_ONLY_PACK = [
        "file.list", "file.search", "file.read_lines", "md.outline", "md.section",
        "git.status", "git.log", "git.diff", "git.show", "web.search", "web.read",
    ];

    // DLQ-61: a draft names a path when it holds a file name with an extension, or a path that starts
    // at /, ./, ../ or ~/. A tool's own name looks like a file name, so installed names are taken out first.
    function namesPath(text, catalog) {
        const rest = text.replace(/\b[a-z]\w*(?:\.[a-z]\w*)+\b/g, name => (Object.hasOwn(catalog, name) ? " " : name));
        return /(?:^|[\s"'`(])(?:~|\.{1,2})?[\\/][\w.-]|\b[\w-]{2,}\.[a-z][a-z0-9]{0,7}\b/.test(rest);
    }

    // DLQ-32: `toolless` is true when Ollama's own list for the selected model has no tools entry.
    function choose({ mode, prompt, catalog, selected, attached, toolless }) {
        if (mode === "chat" || attached || toolless || !prompt.trim()) return [];
        if (mode === "custom") return [...selected].filter(name => Object.hasOwn(catalog, name)).sort();
        const eligibleTool = name => {
            const meta = Object.hasOwn(catalog, name) && catalog[name];
            return meta && meta.approval_required === false &&
                (["read", "read_files", "read_system"].includes(meta.permission) ||
                 (["web.search", "web.read"].includes(name) && meta.permission === "public_network"));
        };
        if (mode === "pack") return READ_ONLY_PACK.filter(eligibleTool);
        const text = prompt.toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, " ");
        // "What does README.md say?" asks for a file. Any other "what does" asks for an explanation.
        const asksFile = /\bwhat does\b.{0,80}\b(?:say|contain)\b/.test(text) && (namesPath(text, catalog) || NAMED_DOCUMENT.test(text));
        if (mode !== "auto" || (!asksFile && /\bwhat does\b/.test(text)) || /\b(?:no tools?|without (?:using )?(?:any )?tools?|(?:do not|don't) (?:use|call) (?:any )?tools?|explain how|how (?:do|can) i)\b/.test(text)) return [];
        const candidates = new Set();
        const eligible = eligibleTool;
        // Named tools take precedence, including installed read-only expansion tools.
        for (const name of text.match(/\b[a-z]\w*(?:\.[a-z]\w*)+\b/g) || []) {
            if (eligible(name)) candidates.add(name);
        }
        const wantsNews = news.test(text) && !notNews.test(text);
        if (wantsNews) for (const name of ["web.search", "web.read"]) if (eligible(name)) candidates.add(name);
        for (const [name, pattern] of rules) {
            if (name.startsWith("file.") && (/https?:\/\//.test(text) || (wantsNews && siteName.test(text)))) continue;
            if (pattern.test(text) && eligible(name)) candidates.add(name);
        }
        const asksContent = asksFile || /\bwhat(?:'s| is) in\b/.test(text);
        if (asksContent && namesPath(text, catalog) && !/https?:\/\//.test(text) && !siteName.test(text) && eligible("file.read")) {
            candidates.add("file.read");
        }
        // A web search gives links only, so the tool that opens one comes along.
        const wantsCurrent = !candidates.size && current.test(text) && !notNews.test(text) && !ownWork.test(text);
        if (wantsCurrent || candidates.has("web.search")) {
            for (const name of ["web.search", "web.read"]) if (eligible(name)) candidates.add(name);
        }
        if (candidates.has("file.read_lines") && !text.includes("file.read ")) candidates.delete("file.read");
        // DLQ-61: a Markdown tool needs a path. A draft that names none also gets the tools that find one.
        if ((candidates.has("md.outline") || candidates.has("md.section")) && !/https?:\/\//.test(text) && !namesPath(text, catalog)) {
            for (const name of ["file.search", "file.list"]) if (eligible(name)) candidates.add(name);
        }
        return [...candidates].slice(0, 4);
    }
    return { choose, READ_ONLY_PACK };
})();
