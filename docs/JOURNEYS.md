# DaveLLM user journeys

Start with the [user guide](USER_GUIDE.md). These identifiers follow the current interface, reviewed December 26, 2026. They do not assume the numbering of the earlier external audit.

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
| J09 | Create or attach a project | Browser | [static/console.js](../static/console.js) | [browser_sidebar.cjs](../tests/browser_sidebar.cjs) An explicit attachment affects future requests. |
| J10 | Choose an output folder | Browser | [static/app.js](../static/app.js) | [browser_project_files.cjs](../tests/browser_project_files.cjs) Save and reopen show the selected directory. |
| J11 | Upload a project reference | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) An attached indexed file contributes eligible chunks. |
| J12 | Preview the next request | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) Preview reports context in order without sending. |
| J13 | Save layered instructions | API | [app.py](../app.py) | [test_api_contracts.py](../tests/test_api_contracts.py) A saved override affects the next message. |
| J14 | Edit and restore BRAIN | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) Restoring a revision preserves protected tiers. |
| J15 | Review generated artifacts | API | [project_context.py](../project_context.py) | [test_project_context.py](../tests/test_project_context.py) An eligible reply appears in project artifacts. |
| J16 | Save project notes | API | [static/app.js](../static/app.js) | [test_api_contracts.py](../tests/test_api_contracts.py) Reopening loads notes for that project only. |
| J17 | Attach text and photos | UI | [static/composer.js](../static/composer.js) | [test_composer.mjs](../tests/test_composer.mjs) Text and images share a draft. Unsupported documents produce a warning. |
| J18 | Transcribe audio | Configured router | [static/app.js](../static/app.js) | [test_security_and_frontend.py](../tests/test_security_and_frontend.py) A configured speech runtime returns text. Setup errors explain the fallback. |
| J19 | Choose read tools | Browser | [static/tool-routing.js](../static/tool-routing.js) | [browser_tool_picker.cjs](../tests/browser_tool_picker.cjs) Auto suggests read tools and Custom honors explicit selection. |
| J20 | Review a proposed edit | UI | [static/run-ledger.js](../static/run-ledger.js) | [test_approval_preview.mjs](../tests/test_approval_preview.mjs) The preview identifies the file, old text and replacement. |
| J21 | Check the cluster | Browser | [static/console.js](../static/console.js) | [browser_console.cjs](../tests/browser_console.cjs) Opening Cluster requests status. Chat does not poll it. |
| J22 | Use the image generator | Configured router | [static/image-dialog.js](../static/image-dialog.js) | [browser_image_dialog.cjs](../tests/browser_image_dialog.cjs) The dialog reports disabled features or shows a generated draft. |
| J23 | Supervise Computer Use | Configured desktop | [static/computer-use.js](../static/computer-use.js) | [browser_computer_use.cjs](../tests/browser_computer_use.cjs) The Live view shows the proposed action and operator controls. |
| J24 | Change settings and notifications | UI | [static/notifications.js](../static/notifications.js) | [test_notifications.mjs](../tests/test_notifications.mjs) The preference controls background notices. Physical delivery needs a device check. |

## Outstanding workflows

PDF and Word extraction (DLQ-97), project management beyond creation and attachment (DLQ-99), and backup and restore (DLQ-100) remain separate work. The user study in DLQ-102 is pending. Test new releases against the [specification](../PROJECT_SPEC.md) and the guide’s [known limits](USER_GUIDE.md#limits-to-know).
