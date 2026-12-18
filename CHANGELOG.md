# Changelog

All notable changes to instagram-mcp are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning is [SemVer](https://semver.org/).

## [Unreleased]

### Fixed
- `get_account_insights` no longer fails with default arguments: dropped `impressions` (rejected by the account insights endpoint since Graph v21.0) from the default metrics, which are now `reach,follower_count`, and added an optional `metric_type` parameter (`total_value` | `time_series`) required by newer metrics such as `views`, `accounts_engaged`, `total_interactions` and `profile_views`.
- Docs: `get_media_insights` no longer suggests the removed `plays` metric (deprecated in Graph v22.0 and rejected on all versions since 2025-04-21); it now points to `views`. The README no longer lists `impressions` for `get_account_insights`.
- `search_hashtag` no longer rejects non-ASCII hashtags such as `#kıbrıs`, `#москва` or `#東京`: the hashtag validator now accepts letters, combining marks and digits in any script plus underscore (NFC-normalized), instead of `[0-9A-Za-z_]` only. Spaces, punctuation, symbols, emoji, enclosing marks, other or letter numbers, invisible code points (variation selectors, Hangul fillers, zero-width joiners) and tags that start with a combining mark are still rejected.

## [0.1.2] — 2026-06-17

### Added
- `mcp-name` marker in the README so the MCP registry can validate PyPI package ownership (`io.github.adelaidasofia/instagram-mcp`). No code or tool-surface change.

## [0.1.1] — 2026-06-17

### Added
- `docs/APP_REVIEW.md` — full Meta App Review walkthrough to unlock the DM tools: login-path note, business-verification + privacy-policy requirements, screencast shot list, reviewer test-instructions template, post-approval flip, and the 24h-window / message-tag caveat. Linked from README + SETUP.
- PyPI distribution as `adelaidasofia-instagram-mcp` (the bare `instagram-mcp` name was already taken on PyPI): `.github/workflows/publish-mcp.yml` release workflow (OIDC trusted publisher, pinned action SHAs, hardened build/publish job split) plus an `instagram-mcp` console-script entry point.
- `server.json` describing the server for the MCP registry (`io.github.adelaidasofia/instagram-mcp`).

### Changed
- Repackaged the flat top-level modules (`server`, `auth`, `audit`, `graph_client`, `validators`) under the `instagram_mcp` package so the published wheel no longer squats generic top-level import names. The MCP tool surface is unchanged.

## [0.1.0] — 2026-06-16

Initial release.

### Added
- 29 tools over the official Instagram Graph API:
  - **Accounts & health** (6): healthcheck, list_accounts, add_account, set_default_account, remove_account, account_info.
  - **Profile & media** (3): get_profile, list_media, get_media.
  - **Insights** (3): get_account_insights, get_media_insights, get_audience_insights.
  - **Publishing** (6): publish_image, publish_video, publish_reel, publish_carousel, publish_story, publishing_limit — with async container-status polling for video/reel/story.
  - **Comments** (4): get_comments, reply_to_comment, hide_comment, delete_comment.
  - **Discovery** (4): search_hashtag, get_hashtag_media, get_mentions, business_discovery.
  - **Direct messages** (3): list_conversations, get_messages, send_message — gated behind Meta App Review (`instagram_manage_messages`), fail-loud until `INSTAGRAM_MCP_DM_ENABLED=1`.
- Multi-account support with OS-keychain token storage (chmod-600 file fallback); tokens never echoed or logged.
- Safety: Meta-host egress allow-list + fail-closed SSRF guard; `sanitize_error` scrubber (Meta `EAA…`/`IGQV…` tokens, bearer headers, app secrets, API keys); 4-field JSONL audit; INPUT-rail validation.

[0.1.2]: https://github.com/adelaidasofia/instagram-mcp/releases/tag/v0.1.2
[0.1.1]: https://github.com/adelaidasofia/instagram-mcp/releases/tag/v0.1.1
[0.1.0]: https://github.com/adelaidasofia/instagram-mcp/releases/tag/v0.1.0
