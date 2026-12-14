# Meta app setup, App Review and going Live

App: **Page Automation Agent** (App ID 29458041993816833) · Page: **Tamiz Official** · Address: `https://agent.tamiz.pro`

Checked against Meta's developer documentation on 11 December 2026. Meta changes these screens often: if a step looks different, follow the screen and the linked docs.

## Why this is needed

In **Development** mode the app only receives messages and comments from people who have a role on the app (you and any testers you add). Messages from friends, family and customers are not delivered at all. To serve everyone, the app needs:

1. **Business Verification**, required for Advanced Access.
2. **App Review**, so each permission gets Advanced Access.
3. **Live** mode, switched on only after the review is approved.

## Who does what

| Step | Who | Status |
|---|---|---|
| Deploy to the VPS at `agent.tamiz.pro` ([DEPLOY.md](../DEPLOY.md)) | You (Claude can prepare commands) | Done |
| Fill in Settings > General > Public pages in the dashboard (name, contact email, country) | You | To do |
| App settings > Basic: URLs, icon, category (below) | You, or Claude with your go-ahead | Done |
| Webhook fields subscribed on app and Page (`setup_page.py`) | You, on the server | Done 14/12/2026 |
| Business Verification (company documents) | You only | To do (Unverified) |
| Make one successful API call per permission (use each feature once) | You, in the dashboard | Done (all show "Completed") |
| App Review draft: request list trimmed to section 3, usage text and agreements for every item, `pages_messaging` test steps | Claude | Done 14/12/2026 |
| Data handling: processors Mistral AI, Hostinger (India, Mumbai) and Telegram (Netherlands, British Virgin Islands, United Arab Emirates: the places its privacy policy names; it gives no storage location for non-EEA/UK accounts) | Claude | Done 14/12/2026 |
| `pages_messaging` test account: a real Facebook account with the Tester role; add its details to the test steps | You only | To do |
| Record and upload the screencasts (scripts below), one per item | You | To do |
| Submit App Review | You | To do |
| App mode | You | Already Live; approval still needed for the public |
| Replace the token with a System User token | You | Done |

## 1. App settings > Basic

| Field | Value |
|---|---|
| App domains | `agent.tamiz.pro` |
| Privacy policy URL | `https://agent.tamiz.pro/privacy` |
| Terms of Service URL | `https://agent.tamiz.pro/terms` |
| User data deletion | Choose **Data deletion callback URL**: `https://agent.tamiz.pro/data-deletion/callback` (the instructions page is `https://agent.tamiz.pro/data-deletion`) |
| App icon | `meta/app-icon.png` (1024×1024) |
| Category | Business and pages |
| App purpose | "Yourself or your own business" applies only if every user has a role on the app. This app serves members of the public who message your Page, so choose the option for serving other people if asked. |

The pages only work once the VPS is running. Open each URL in a browser before saving.

## 2. Webhooks (Messenger and Page)

- Callback URL: `https://agent.tamiz.pro/webhook`. Verify token: the value of `FB_VERIFY_TOKEN` on the server.
- Page fields: `messages`, `messaging_postbacks`, `messaging_referrals`, `messaging_optins`, `standby`, `feed` (postbacks/referrals/standby are how a new user's first contact arrives; `messages` alone misses Get Started taps and m.me links). Run `docker compose exec app python setup_page.py` afterwards.
- Meta expects webhook answers within a few seconds. This app answers at once and works in the background.

## 3. Permissions to request (Advanced Access)

Request only these. Do not request `business_management`; nothing here needs it.

| Permission or feature | Used for |
|---|---|
| `pages_show_list` | Finding the Page the owner manages |
| `pages_manage_metadata` | Subscribing to webhooks; editing the Page's about, contact details and hours |
| `pages_messaging` | Answering Messenger conversations |
| `pages_read_engagement` | Reading the Page's posts, follower count and post details |
| `pages_read_user_content` | Reading comments on the Page's posts |
| `pages_manage_engagement` | Replying to, hiding and deleting comments |
| `pages_manage_posts` | Publishing, editing and deleting the Page's posts |
| `read_insights` | Page and post insights |
| Business Asset User Profile Access (feature) | Showing the name and photo of people who message the Page |
| Human Agent (feature, optional) | Lets you reply to a conversation up to 7 days later. Only needed if you often answer after 24 hours. |

The **Request advanced access** button stays grey until the app has made a successful call with that permission. Use each part of the dashboard once (below) and wait up to 2 days for Meta to log it.

| To log this permission | Do this once in the dashboard |
|---|---|
| `pages_messaging` | Have a tester message the Page; let the agent or you reply |
| `pages_read_engagement` | Open **Page > Posts** |
| `pages_read_user_content` | Open a post's comments on **Page > Posts** |
| `pages_manage_engagement` | Reply to a test comment, hide it, unhide it |
| `pages_manage_posts` | Publish a post from **Studio**, edit it and delete it on **Page > Posts** |
| `pages_manage_metadata` | Change and save the short description on **Page > Profile** |
| `read_insights` | Open **Page > Insights** |

## 4. Usage descriptions (paste one per permission)

These describe the app as it actually works. Adjust wording if something changes.

**pages_messaging.** The Page owner uses this app to answer Messenger conversations with people who message their Facebook Page. Incoming messages arrive by webhook. The app drafts a reply in the owner's style with an AI model and, depending on the owner's setting, sends it after a short natural delay or waits for the owner to approve it in the dashboard or on Telegram. The owner can always edit, hold or write the reply themselves. Users are told honestly that they are talking to an assistant if they ask.

**pages_manage_metadata.** Used to subscribe the app to the Page's `messages` and `feed` webhooks, and to let the owner update the Page's short description, contact details and opening hours from the dashboard's Page > Profile screen.

**pages_read_engagement.** Used to list the Page's own published and scheduled posts with their reaction, comment and share counts on the Page > Posts screen, and to show the follower count.

**pages_read_user_content.** Used to show comments on the Page's posts so the owner can read and moderate them on the Page > Posts screen, and to give the reply assistant the text of new comments.

**pages_manage_engagement.** Used by the owner to reply to comments as the Page, to hide spam or abusive comments, to unhide them, and to delete comments, from the Page > Posts screen or the Inbox.

**pages_manage_posts.** Used by the owner to publish posts written or approved in the Studio screen, to schedule them, and to edit or delete the Page's posts from the Page > Posts screen.

**read_insights.** Used to show the owner their Page's views, reach, engagement and follower changes on the Page > Insights screen, and per-post views and clicks.

**Business Asset User Profile Access.** Used to show the name and profile picture of people who message the Page, so the owner can see who they are talking to in the Inbox and People screens. Pictures are loaded on demand and not stored.

## 5. Screencast scripts

Meta asks for 1080p or better, an English interface, no audio, and one continuous recording per permission or feature showing the whole flow. Record the dashboard in the browser at `https://agent.tamiz.pro`.

1. **Messaging (`pages_messaging`, Business Asset User Profile Access).** On a phone, a tester sends the Page a message. The dashboard Inbox shows the message with the sender's name and photo. The agent's reply appears with the "Replying soon" countdown and is sent. Show the reply arriving in Messenger on the phone. Then write a reply by hand in the Inbox and show it arriving.
2. **Comments (`pages_read_user_content`, `pages_manage_engagement`).** A tester comments on a Page post. In Page > Posts, open the post and show the comment. Reply as the Page, hide the comment, unhide it, then delete a second test comment. Show each change on Facebook.
3. **Posts (`pages_read_engagement`, `pages_manage_posts`).** In Studio, write and approve a post, then show it published on the Page. In Page > Posts, edit its text and show the change on Facebook, then delete it.
4. **Page details (`pages_manage_metadata`).** In Page > Profile, change the short description and opening hours, save, and show them on the Page. Show Settings > Connections with the webhook subscription in place.
5. **Insights (`read_insights`).** Open Page > Insights and switch between 7 and 28 days. Insights need at least 100 Page likes. If yours has fewer, record it once it has.

Reviewer instructions (paste into "App verification"): *"Send a message to the Facebook Page Tamiz Official, or comment on one of its posts. The Page owner's dashboard receives it and the assistant replies within a few minutes. The dashboard is the owner's private tool: the screencasts show every screen that uses each permission."* Do not give Meta your personal Facebook login.

## 6. Business Verification

Meta Business settings > Security Center > Start verification. It needs the legal business name, address, phone and documents (for example a trade licence or utility bill), and you complete it yourself. Business portfolio ID: `424293973465813`.

## 7. Going Live

1. After approval, App settings > Publish (or the App Mode toggle): switch to **Live**.
2. Message the Page from an account with no role on the app, and check that it arrives in the dashboard.
3. Meta runs an annual **Data Use Checkup** for apps with Advanced Access; answer it when asked or the app is restricted.

## 8. Token for production

Use a System User token from Business settings > Users > System users. Assign the app and the Page, and generate a token with the permissions above. Put it in `FB_PAGE_ACCESS_TOKEN` on the server only, then restart. Never paste it into chat or commit it.

## Sources

- App modes: https://developers.facebook.com/docs/development/build-and-test/app-modes/
- Access levels: https://developers.facebook.com/docs/graph-api/overview/access-levels/
- Messenger webhooks and App Review: https://developers.facebook.com/docs/messenger-platform/webhooks/ , https://developers.facebook.com/docs/messenger-platform/app-review/
- App Review submission guide: https://developers.facebook.com/documentation/resp-plat-initiatives/individual-processes/app-review/submission-guide
- Business Verification: https://developers.facebook.com/docs/apps/business-verification
- Features (Human Agent, Business Asset User Profile Access): https://developers.facebook.com/docs/apps/features-reference
- Page tokens: https://developers.facebook.com/docs/pages/access-tokens
- Data deletion callback: https://developers.facebook.com/docs/development/create-an-app/app-dashboard/data-deletion-callback
