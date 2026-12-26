# Your first project in DaveLLM

Use this guide on a machine where DaveLLM is already installed. Start with a small text file that you can share with the selected model. A rehearsal schedule or a list of tasks will work.

## Connect and send a question

1. Open **DaveLLM Launcher** on the configured Mac. The desktop app uses Keychain. In a browser, use the address supplied by the operator. Enter your key in **Connect to DaveLLM**. A rejected key leaves the dialog open. Use **Settings** to change it later.
2. In **Chat**, open **Node** or **Model**. Choose an online node and a model from its list, then choose **Done** in **Send to**. If there are no models, check **Cluster** for the node’s status. The operator may need to start the service or install a model.
3. On narrow screens, open **Toggle conversations** to find the chat list and search. Select **New conversation** (the plus sign). Choose **Chat** in the tool menu if visible. Ask “What are three ways to prepare for a rehearsal?” Press **Send** or Enter. Shift+Enter adds a line. The answer appears in the conversation. **Stop** interrupts it.
4. In **Conversations**, enter “rehearsal” in **Search all conversations**, press Enter and select a result. Search checks titles and message text. To organize the list, choose a project or **All Projects**, then sort by title or recency. To start with a preset, choose **Starting mode** and **Start a chat in this mode**.

## Give the model project material

1. Open **Projects**, choose **New project** and name it “Rehearsal”. In **Instructions**, enter “Use the schedule for times. Flag missing information.” Select **Create project**, then **Open project**.
2. In **Project Home**, choose **Files**, choose your text file, then **Upload**. Check that it is indexed and attached. Select **Start project chat**. To use an earlier chat instead, close Project Home, return to **Chat**, reopen that conversation, then reopen the project and select **Attach active chat**. Filtering the sidebar does not attach a project.
3. In **Chat**, check the project name above the message. Type “List the calls in time order and flag conflicts.” Before sending, open **Project Home** and use **Next request** and **Preview context** to check what fits. Go back to **Chat** and send.
4. In **Project Home**, select **Artifacts** and **Open** on the reply. Earlier replies can appear under the same title. Open each until you find the right reply and check it against the schedule. Use **Pin** to keep a useful result handy. If nothing appears, check the chat’s attached project and wait for a complete reply. In Chat, choose **Add to notepad** on a reply, or write your own notes in **Notepad**. **Send to chat** uses the full note.
5. For lasting facts, select **BRAIN**, put a short item under **Pinned facts and decisions** and choose **Save BRAIN**. Check the new revision. To return to earlier content, choose a saved revision and **Restore revision**. Preview the next request to check which facts and files will reach the model.

## Attach material to just one question

Choose **Attach**, then **File** for text or the image picker for photos. You can also drop files on the composer or paste them. Check the file names and image count before sending. Pick a vision model to ask about a picture. Ask “Which items are in the photo but missing from the list?”

For speech, choose an audio file and **Transcribe**. Review the text in the message box before sending. If transcription is unavailable, type the question. For an incomplete answer, use **Continue** when offered. **Ask again** retries a question with no answer. Reattach photos for a new request that needs them.

## Review a file change

1. Work on a disposable copy. In **Project Home**, open **Instructions**, choose **Choose folder**, select an allowed output folder, then **Save project settings**. A reference uploaded to Files is distinct from an editable file in that folder.
2. Start a project chat using a model with tools. Remove any one-time attachments. **Auto** suggests read tools. To request an edit, select **Custom**, open **Tools**, and choose `file.edit`. If there is no tool menu, check the model and ask the operator whether tools are enabled.
3. Ask for a single specific change, such as “In schedule.md replace the heading Rehearsal with Dress rehearsal.” Read the file path, old text and replacement in **Tool activity**. **Reject** if anything is wrong. **Approve once** authorizes just the displayed call. Check each further request separately.
4. Check the tool result and reopen the file to verify the change. Open **Live** only for a configured Computer Use session. Review the proposed action there before allowing it.

## Other controls

- To make a picture on a configured image host, choose **Attach**, then **Generate**, enter a description and choose **Generate draft**. Check the result in **Gallery**. **Export PNG** saves a copy.
- To change background alerts, open **Settings** and look under **Notifications**. If an alert never appears, check the operating system’s notification permission for the app.
- In a long chat, look for the line marking what the model remembers verbatim. Check older details against the original messages before relying on a summary.

## Limits to know

- Use UTF-8 text for references. Convert PDF and Word documents to text first. The chat and project pickers warn about unsupported documents. Project references have a 10 MB limit. Each inline file can be up to 1 MiB. The message and all included text must fit within 100,000 characters.
- A message can include up to three photos in the composer. Resize a photo if its encoded copy exceeds 5 MiB. Attachments use plain chat. A selected model may lack vision, tools or both.
- An API key belongs to the current browser tab. The desktop login and the browser login are separate. Never paste credentials into a conversation.
- A long chat can exceed the selected model’s context. Check the context preview, and keep durable instructions in the project. Pending approvals expire and do not survive router restarts.
- There is no in-app project rename, project deletion or complete backup and restore workflow. Exporting a conversation is not a backup of its project.

See the [journey map](JOURNEYS.md) for coverage and the [operator guide](OPERATIONS.md) for setup.
