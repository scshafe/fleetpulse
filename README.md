# fleetpulse

Health checks for a small personal fleet at a glance: an iOS app with a
home-screen widget, and a backend that collects what each project, virtual
machine or other reporter says about itself. A reporter that goes quiet is
shown as a problem, and old data is never shown as healthy.

- Brief: [docs/brief.md](docs/brief.md). Design: [docs/design.md](docs/design.md)
  (proposed; the owner's decisions are listed at its end).
- [ios/](ios/): the app and its widget.
- [server/](server/): the backend that collects and serves the statuses.

## Verify

```sh
./scripts/verify      # the repository tests (standard library unittest)
```

## License

MIT (`LICENSE`).
