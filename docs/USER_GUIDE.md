# Your first project in DaveLLM

Start on a machine where DaveLLM is already installed. Use sample files you can share with the selected model. The last exercise needs a folder where the operator has enabled edits.

## Connect and send a question

1. Open **DaveLLM Launcher** on the configured Mac. The desktop app uses Keychain. In a browser, use the address supplied by the operator. Enter your key in **Connect to DaveLLM**. A rejected key leaves the dialog open. Use **Settings** to change it later.
2. In **Chat**, open **Node** or **Model**. In **Send to**, pick an online node and read the labels beside its models. **Chat only** works for text. Choose **vision** for photos or **tools** for the edit below. If capabilities are unknown, check with the operator. Select a model and choose **Done**. If the list is empty, check **Cluster**.
3. Select **New conversation** (the plus sign). Choose **Chat** in the tool menu if visible. Ask “What are three ways to prepare for a rehearsal?” Press **Send** or Enter. Shift+Enter adds a line. The answer streams into the chat and the first question supplies its title in the sidebar. **Stop** interrupts the reply.
4. On narrow screens, open **Toggle conversations**. Enter “rehearsal” in **Search all conversations**, press Enter and open a result. Search checks titles and message text. Filter by project or sort by title or recency. For a preset, choose **Starting mode** and **Start a chat in this mode**.

## Attach material to just one question

1. Start a new conversation. Make a small UTF-8 text or CSV file. For example, save these two lines as `rooms.csv`.

   ```csv
   call,room
   Juniper,Orchid 208
   ```

2. Choose **Attach**, then **File**. Select the CSV and check its name above the message box. Ask “Which room is Juniper in?” Send the question. The model receives the file contents with this message. Check the answer against the row above. It should say “Orchid 208”.

To ask about a photo, choose a vision model and use **Image**. You can also drop or paste files. Check the image count before sending. Reattach photos for a new request that needs them. For speech, choose an audio file and **Transcribe**. Review the text before sending. If transcription is unavailable, type the question.

## Give the model project material

1. Open **Projects**, choose **New project** and name it “Rehearsal”. In **Instructions**, enter “Use the schedule for times. Flag missing information.” Select **Create project**, then **Open project**.
2. Save a few calls as `schedule.txt`, one per line, such as “18:25 sound check” and “18:05 Juniper arrive”. In **Project Home**, open **Files**, select **Choose a file**, then **Upload**. Check that the file is indexed and attached. Select **Start project chat**.
3. In **Chat**, check the project name. Type “List the calls in time order and flag conflicts.” Open **Project Home**, select **Next request** and **Preview context**. Check that the schedule fits. Close the dialog and send. Expand **Sources** under the answer and look for `schedule.txt`. Compare the times with the file. If the name is missing, check the attached project and preview again.
4. To use an existing conversation, reopen it in **Chat**, open the project and select **Attach active chat**. Filtering the sidebar does not attach a project.

## Review a file change

1. In an allowed output folder, make a disposable `schedule.md` with one line, `# Rehearsal`. This is separate from the reference uploaded to **Files**.
2. In **Project Home**, open **Instructions**, select **Choose folder**, open the folder, then choose **Use this folder** and **Save project settings**. Wait for confirmation. Select **Start project chat**.
3. Use a model marked **tools** and remove any attachments. **Auto** suggests read tools, and says under the message box when it picked none. Select **Custom**. If **Choose tools** is closed, open **Tools**. Clear prior selections, choose only `file.edit` and close the picker. If it is missing, ask the operator to check extended tools.
4. Send “In schedule.md replace the heading # Rehearsal with # Dress rehearsal.” Under **Tool activity**, look for **Review this action**. Check the folder, file, old text and replacement. The file should still say `# Rehearsal`. **Reject** a wrong proposal. **Approve once** allows only this edit. Review any further requests separately.
5. Wait for the edit to finish, then reopen the copy. Its heading should now read `# Dress rehearsal`.

## Other controls

- Press Cmd K on a Mac or Ctrl K elsewhere to open the command palette. For an incomplete answer, use **Continue** when offered. **Ask again** retries a question with no answer.
- In **Project Home**, choose **Artifacts** and **Open** to inspect a saved reply. Earlier replies can share a title. Use **Pin** to keep one handy. **Add to notepad** saves a reply to project notes. **Send to chat** uses the full note.
- To rename a project, open **Project Home**, change **Project name** under **Instructions** and choose **Save project settings**. **Delete project** asks first, then removes the project's instructions, BRAIN, files, artifacts and notepad for good. Its chats stay in the list, with no project.
- Under **BRAIN**, add a lasting fact to **Pinned facts and decisions** and choose **Save BRAIN**. Check the new revision. Select an earlier revision and **Restore revision** to recover its contents.
- Open **Live** only for a configured Computer Use session. Review each proposed action there before allowing it.
- On a configured image host, choose **Attach**, then **Generate** to open the image dialog. Enter a description and choose **Generate draft**. Check **Gallery**. **Export PNG** saves a copy.
- To change background alerts, open **Settings** and look under **Notifications**. If an alert never appears, check the operating system’s notification permission for the app.
- In a long chat, look for the line marking what the model remembers verbatim. Check older details against the original messages before relying on a summary.

## Limits to know

- Use text, PDF or Word (`.docx`) files, in a chat and as project references. A scanned PDF holds only pictures, so it has no text to read, and a file with a password has to be saved without one first. Save an old `.doc` file as `.docx` or PDF. Text in headers, footers, notes and pictures of a Word file is left out. Project references, and PDF and Word files in a chat, can be up to 10 MB. Other files in a chat can be up to 1 MiB each. The message and all included text must fit within 100,000 characters.
- A message can include up to three photos in the composer. Resize a photo if its encoded copy exceeds 5 MiB. Attachments use plain chat. A selected model may lack vision, tools or both.
- An API key belongs to the current browser tab. The desktop login and the browser login are separate. Never paste credentials into a conversation.
- A long chat can exceed the selected model’s context. Check the context preview, and keep durable instructions in the project. Pending approvals expire and do not survive router restarts.
- A backup is made only when you ask for one: open **Settings** and choose **Download backup**. The file holds every chat and project, the project files and your instructions, and anyone who has it can read it. It leaves out generated images, ratings and statistics. **Restore a backup** works only on a DaveLLM with no chats and no projects, so it cannot bring one deleted project back into the others. A backup can be up to 512 MB. Exporting a conversation is not a backup of its project.

See the [journey map](JOURNEYS.md) for coverage and the [operator guide](OPERATIONS.md) for setup.
