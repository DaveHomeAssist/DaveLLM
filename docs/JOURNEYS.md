# DaveLLM user journeys

Start with the [user guide](USER_GUIDE.md). J01 to J24 identify interface features. For the original numbered scenarios and their results, use the [December 24 audit](#december-24-audit) below.

**Browser** marks an implemented path covered by a browser fixture. **API** marks an implemented router contract. **UI** marks a client unit test. **Configured** paths require the named service or device for real use. Fixtures do not establish model quality, a live install or human acceptance.

| ID | Goal | State | Implementation | Test and expected result |
| --- | --- | --- | --- | --- |
| J01 | Open the desktop app | Configured Mac | [desktop/main.js](../desktop/main.js) | [test_desktop_lifecycle.mjs](../tests/test_desktop_lifecycle.mjs) The router proves its identity before the credential is sent. |
| J02 | Connect in a browser | Browser | [static/app.js](../static/app.js) | [browser_console.cjs](../tests/browser_console.cjs) A rejected key stays out of storage. A valid retry connects. |
| J03 | Choose an online node and model | Browser | [static/runtime-picker.js](../static/runtime-picker.js) | [browser_console.cjs](../tests/browser_console.cjs) The model list comes from the selected node. |
| J04 | Start a conversation and send | Browser | [static/composer.js](../static/composer.js) | [browser_console.cjs](../tests/browser_console.cjs) Text streams into the selected chat. |
| J05 | Choose a starting mode | API | [app.py](../app.py) | [test_api_contracts.py](../tests/test_api_contracts.py) The chosen template contributes to one system prompt. |
| J06 | Stop and retry a reply | Browser | [static/composer.js](../static/composer.js) | [browser_console.cjs](../tests/browser_console.cjs) Stop preserves a retry path. An empty reply leaves Ask again. |
| J07 | Search and reopen chats | API | [app.py](../app.py) | [test_api_contracts.py](../tests/test_api_contracts.py) A title and text in different owned chats all appear. |
| J08 | Organize the sidebar | Browser | [static/app.js](../static/app.js) | [browser_sidebar.cjs](../tests/browser_sidebar.cjs) Filtering and sorting preserve chat identity. |
| J09 | Create, attach, rename or delete a project | Browser | [static/console.js](../static/console.js) | [browser_sidebar.cjs](../tests/browser_sidebar.cjs) An explicit attachment affects future requests. |
| J10 | Choose an output folder | Browser | [static/app.js](../static/app.js) | [browser_project_files.cjs](../tests/browser_project_files.cjs) Save and reopen show the selected directory. |
| J11 | Upload a project reference | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) An attached indexed file contributes eligible chunks. |
| J12 | Preview the next request | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) Preview reports context in order without sending. |
| J13 | Save layered instructions | API | [app.py](../app.py) | [test_api_contracts.py](../tests/test_api_contracts.py) A saved override affects the next message. |
| J14 | Edit and restore BRAIN | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) Restoring a revision preserves protected tiers. |
| J15 | Review generated artifacts | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) An eligible reply appears in project artifacts. |
| J16 | Save project notes | API | [static/app.js](../static/app.js) | [test_api_contracts.py](../tests/test_api_contracts.py) Reopening loads notes for that project only. |
| J17 | Attach text and photos | UI | [static/composer.js](../static/composer.js) | [test_composer.mjs](../tests/test_composer.mjs) Text, documents and images share a draft. A document that cannot be read produces a warning. |
| J18 | Transcribe audio | Configured router | [static/app.js](../static/app.js) | [test_security_and_frontend.py](../tests/test_security_and_frontend.py) A configured speech runtime returns text. Setup errors explain the fallback. |
| J19 | Choose read tools | Browser | [static/tool-routing.js](../static/tool-routing.js) | [browser_tool_picker.cjs](../tests/browser_tool_picker.cjs) Auto suggests read tools and Custom honors explicit selection. |
| J20 | Review a proposed edit | UI | [static/run-ledger.js](../static/run-ledger.js) | [test_approval_preview.mjs](../tests/test_approval_preview.mjs) The preview identifies the file, old text and replacement. |
| J21 | Check the cluster | Browser | [static/console.js](../static/console.js) | [browser_console.cjs](../tests/browser_console.cjs) Opening Cluster requests status. Chat does not poll it. |
| J22 | Use the image generator | Configured router | [static/image-dialog.js](../static/image-dialog.js) | [browser_image_dialog.cjs](../tests/browser_image_dialog.cjs) The dialog reports disabled features or shows a generated draft. |
| J23 | Supervise Computer Use | Configured desktop | [static/computer-use.js](../static/computer-use.js) | [browser_computer_use.cjs](../tests/browser_computer_use.cjs) The Live view shows the proposed action and operator controls. |
| J25 | Back up and restore | Browser | [davellm_backup.py](../davellm_backup.py) | [browser_backup.cjs](../tests/browser_backup.cjs) A backup of one router brings its chats and projects back on an empty one. |
| J24 | Change settings and notifications | UI | [static/notifications.js](../static/notifications.js) | [test_notifications.mjs](../tests/test_notifications.mjs) The preference controls background notices. Physical delivery needs a device check. |

## December 24 audit

The audit at `cf4c100` combined a browser walkthrough using a stand-in model, earlier live checks and repository tests. The result column records what the audit found then. The last column points to the December 26 implementation and tests by interface ID or gives a manual check. Only the five linked guide exercises were replayed together for DLQ-106. They used the real router, browser, storage and approvals with a stand-in model and disposable files.

| Audit | Journey | Original result | Current coverage and check |
| --- | --- | --- | --- |
| 1 | First open | Completed | J02, J03. [Connect](USER_GUIDE.md#connect-and-send-a-question) and check the capability labels beside the models. |
| 2 | Wrong key | Failed | J02. Enter an invalid key and retry in the same dialog. |
| 3 | Ask a question | Completed | J04. [Send](USER_GUIDE.md#connect-and-send-a-question) and watch for partial text followed by a titled chat. |
| 4 | Recover a reply | Completed | J06. Stop preserves partial text. [Continue and Regenerate](../tests/test_reply_redo.py) extend or replace it. |
| 5 | Edit a question | Completed | J04. [Edit and resend](../tests/test_edit_resend.py) opens a copy and keeps the original. |
| 6 | Long conversation | Misleading | J04. Check the memory boundary and [summary failure notice](../tests/test_long_chat_memory.py). |
| 7 | Text or CSV file | Completed | J17. [Attach a CSV](USER_GUIDE.md#attach-material-to-just-one-question) and check a value found only in the file. |
| 8 | PDF or Word file | Completed | J17. Attach a PDF and ask for a value found only in it. A scan, a locked file and an old `.doc` file each say why they cannot be used. |
| 9 | Ask about a photo | Partial | J17. Check the size warning before sending. A real answer requires vision. |
| 10 | Audio file | Setup missing | J18. With speech enabled, check the transcript in the message box. |
| 11 | Project with documents | Completed | J09, J11, J12. [Upload a schedule](USER_GUIDE.md#give-the-model-project-material) and check the file name in the reply’s Sources. |
| 12 | Project notes | Tests only | J16. Reopen the project and check that the note stayed with it. |
| 13 | Ask about files in a folder | Completed | J19. Check the read tool selection and [saved result](../tests/test_tool_ux.py) in the chat. |
| 14 | Same, inside a project | Failed | J10, J19. Check the missing folder guidance, then save an allowed output folder and retry. |
| 15 | Change a file, tool picked by hand | Completed | J20. [Choose file.edit](USER_GUIDE.md#review-a-file-change). Check the copy before approval and after [the approved edit](../tests/test_tool_ux.py). |
| 16 | Change a file in plain words | Misleading | J19, J20. Auto offers reads. Check the hint and select the edit explicitly in Custom. |
| 17 | Find an old chat | Failed | J07. Check matches in titles and message bodies across conversations. |
| 18 | Export or delete a chat | Completed | J08. Check [Markdown export](../tests/test_api_contracts.py). Manually open [Delete](../static/app.js) and cancel the confirmation. |
| 19 | Check the machines | Completed | J21. Open Cluster and inspect status, models, scorecard and history. |
| 20 | Node goes offline | Completed | J03, J04. Check the [offline reason](../tests/test_api_contracts.py) and verify that a refused send preserves the draft. |
| 21 | Use a phone | Partial | J04, J08. Check reading space, sending and sidebar access at phone width. Confirm usability on a device. |
| 22 | Make an image | Generator off | J22. Check the setup notice or save a draft with a configured generator. |
| 23 | Let the model use the computer | Experimental | J23. Check the approval and Stop controls in a supervised session. |
| 24 | Told when work finishes | Tests only | J24. Confirm a background notification on a device with permission. |

## Outstanding workflows

The user study in DLQ-102 is pending. Test new releases against the [specification](../PROJECT_SPEC.md) and the guide’s [known limits](USER_GUIDE.md#limits-to-know).
