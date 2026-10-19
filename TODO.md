# Phase 1: Minimum Viable Product (MVP)

Focus on core pseudonymous publishing, server-managed security, public blog hosting, baseline taxonomy, and standard discussion mechanics.

* ## Identity & Vault Foundation


* [X] **Decoupled AES Architecture:** Server-managed AES vault (`MultiFernet`) with zero SQL foreign keys between `User` accounts and `PenName` records.
* [~] **Plain-Text Emails & LUKS:** Plain-text email storage protected by disk-level LUKS encryption to support standard auth and password resets.
* [X] **Slot Locking & Lifecycle:** Account limits enforced across all states (`active` + `archived` + `pending_deletion`). Includes a 30-day soft-deletion cool-down and read-only archiving on subscription downgrades.
* [x] **Moderation Nuking:** Backend decryption of `encrypted_author_id` on flagged posts allows moderators to identify and ban abusive user clusters site-wide.
* [~] **Moderation tools:** Automated word-list screening, moderation queue, and reporting/hiding for posts and comments.
* ## Blog Content Types & Publishing


* [ ] **Content Types:** Dedicated formats for standalone Essays and Cultural Critique with custom reading-time estimates. (First categories: essay, fiction, journalling)
* [~] **Editor & Settings:** Markdown/Rich-text editor, custom URL slugs canonical URLs, and publish scheduling.
* [x] **Pen Name Switcher:** Zero-latency pen name dropdown selector during drafting, populated instantly via server session caching.
* [ ] **PDF & E-Book Export:** One-click download as PDF and Kindle/EPUB export for offline reading.
* ## Public Blogs & Subdomains


* [ ] **Subdomain Routing:** Public-facing author sites hosted on wildcards (`handle.ourdomain.com`) or custom domains, displaying only public posts.
* [x] **Public Visibility Filter:** Base engine logic that separates publicly accessible blog posts from platform-only content.
* [x] **Pen Name Profiles:** Public profile page per pen name showing paginated public posts, short bio/description, (and avatar?) per `PenName`.
* ## Discovery & Taxonomy

* [ ] **Sitemap:** Surely there is a sitemap generator in Django or something?
* [x] **Hashtag System:** Plain-text tagging (`philosophy`, `cyberpunk`, `essays`) for flat, tag-based aggregation feeds.
* [x] **Global & Feed Discovery:** Chronological "Recent Posts" global feed, "Trending Tags" feed.
* [ ] **RSS**: Automated RSS and Atom feeds?
* [ ] **Basic Search:** Full-text PostgreSQL search across post titles, content, and hashtags.
* [x] **Followers and following system:** Subscribe to other users. Main view is their posts. Clicking _Discover_ has to be a decision taken by the user.
* [x] **Block / Mute:** Bidirectional block + mute per pen, with cascade deletes and feed filtering.
* [x] **Settings & Notifications:** Per-pen `social/settings/` and `social/notifications/` for follow requests, blocks, and mutes.
* [~] **Moderate your followers and following pages:** Single page to remove following and followers, including follow requests you send, and to quickly see everyone you follow or who follows you.
* ## Standard Discussion Layer

* [x] **Private messages:** Encrypted per-conversation messages with inbox per pen_name, threading via parent, and privacy/block handling.
* [x] **Threaded Comments:** Standard nested comment section at the bottom of public posts.
* [x] **Comment Identity:** Authors choose which active pen name to post under.
* [ ] **Comment History:** Private profile page listing your own comments across posts with links back to each thread, similar to Reddit's comment history.

---

# Phase 2: Community & Advanced Features (Post-MVP)

Layer on multi-chapter serials, fine-grained access control, high-signal feedback loops, specialized curation, and pseudonymous reputation.

* ## Serial Fiction & Longform Books


* [ ] **Multi-Chapter Mechanics:** Dedicated serial fiction structure featuring book-level metadata, table of contents management, and previous/next chapter navigation.
* ## Granular Access Control


* [~] **Gated Visibility:** Extended post privacy controls allowing content to be gated for logged-in users only, private reading groups, or designated individual readers.
* [ ] **Followers-only posts:** `Post.Visibility.FOLLOWERS` visible only to followers of the pen name.

* ## Deep Feedback & Copy Editing


* [ ] **Marginalia:** Highlightable text annotations with an author-curated "Top Marginalia" drawer on the main post page.
* [ ] **Private Copy Edits:** Direct inline typo and fact-check suggestions routed straight to the author's private draft room without public comment exposure.
* ## Reputation & Curation


* [ ] **Reader Reputation:** Author-awarded badges (*"Accepted Editor"*, *"Top Critic"*) for frequent, high-value annotators.
* [ ] **Public Curation Shelves:** Dedicated reader handles showcasing public reading lists, highlighted quote collections, and recommended essays.
* ## Inter-Essay & Collaborative Mechanics


* [ ] **Trackbacks 2.0:** Automatic bi-directional links generated when one pen name publishes an explicit response essay to another piece.
* [ ] **Collaborative Anthologies:** Multi-author publications allowing multiple independent pen names to contribute pieces under a single shared publication brand.