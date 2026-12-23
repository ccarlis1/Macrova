---
name: flutter-tester
description: Use when creating, writing, fixing, or reviewing tests for this repo's Flutter app (frontend/test/). Covers DTO and API tests, ChangeNotifier provider tests, widget and screen tests, and the shared fakes and helpers.
---

# Flutter Tester

The app manages state with `provider` and tests with plain `flutter_test`. Riverpod, Mockito,
GetIt, and build_runner are not dependencies, so tests use hand-written fakes and no code
generation.

## Where tests live

| What you're testing | Location | Reuse |
| --- | --- | --- |
| DTOs, `ApiService` | `frontend/test/*_test.dart` | JSON responses in `frontend/test/fixtures/` |
| Providers | `frontend/test/providers/` | `pin_test_helpers.dart` |
| Screens and widgets | `frontend/test/screens/`, `frontend/test/widgets/` | `widget_test_helpers.dart`, `meal_prep_test_helpers.dart` |

## Conventions

- Fake the backend, not the provider: drive the real provider against `MockClient`
  (`package:http/testing.dart`) or an existing fake such as `FakeMealPrepServer` or `FakePinServer`.
- Parse a fixture for response shapes instead of hand-writing JSON, so the test follows the contract.
- Call `SharedPreferences.setMockInitialValues` in setup when the code reads local storage.
- In widget tests that depend on layout, set `tester.view.physicalSize` and `devicePixelRatio`,
  and reset them with `addTearDown`.
- To assert a loading state, hold the response with a `Completer`; don't use `Future.delayed`.
- Cover the success path, the error path, and an absent optional field where a DTO is involved.

## Running tests

From `frontend/`:

```bash
flutter analyze
flutter test                          # all tests
flutter test test/path/to_test.dart   # one file
```
