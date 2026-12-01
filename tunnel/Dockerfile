# syntax=docker/dockerfile:1
# Tunnel image: the official cloudflared binary on Alpine. It is the only way
# into production - the Cloudflare Tunnel connects out to Cloudflare, and
# Cloudflare hands it the requests for goldfishlab.app, so no node has a public
# port or IP.
#
# Why not the official image itself: it is distroless on Debian 13 (no shell),
# and Jelastic accepts a custom container only on a distribution it supports
# (Alpine 3, Debian 12, ...). The sibling project wiemeinsch.ch's first import
# failed on exactly that with "unsupported OS template" (2026-09-27); this
# file is its working answer.
#
# The binary is statically linked, so it runs unchanged on musl. Both bases
# are pinned by digest; Dependabot raises tag and digest together
# (.github/dependabot.yml, directory /tunnel).

FROM cloudflare/cloudflared:2026.11.2@sha256:55c7e3e8d89d5e8d20b75a82f3602cbf98e06db406e73e282073cfdc5a9a3af6 AS cloudflared

FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
COPY --from=cloudflared /usr/local/bin/cloudflared /usr/local/bin/cloudflared
# The same non-root uid as the official image (distroless `nonroot`).
USER 65532:65532
# The token arrives at run time as TUNNEL_TOKEN from the node's environment,
# never from the image. No self-updates: an upgrade is a new image.
ENTRYPOINT ["cloudflared", "--no-autoupdate"]
CMD ["tunnel", "run"]
