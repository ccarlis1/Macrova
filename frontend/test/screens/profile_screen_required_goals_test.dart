import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:macrova/features/agent/llm_config_provider.dart';
import 'package:macrova/providers/profile_provider.dart';
import 'package:macrova/screens/profile_screen.dart';
import 'package:macrova/theme/app_theme.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../providers/profile_provider_defaults_test.dart'
    show FakeMicronutrientDefaultsServer;

// Profile: the Required switch on each micronutrient goal, and the refusal of
// a Required goal above its daily upper limit.

Future<ProfileProvider> _pumpProfile(
  WidgetTester tester, {
  FakeMicronutrientDefaultsServer? server,
  String demographic = 'adult_male',
  Map<String, double> goals = const {'iron_mg': 18, 'sodium_mg': 1500},
  List<String> required = const [],
}) async {
  tester.view.physicalSize = const Size(1000, 5000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  SharedPreferences.setMockInitialValues({
    'user_profile': jsonEncode({
      'demographic_group': demographic,
      'micronutrient_goals': goals,
      'micronutrient_must_meet': required,
      'micronutrient_weekly_min_fraction': 0.8,
    }),
  });
  final profile = (server ?? FakeMicronutrientDefaultsServer()).provider();
  await profile.load();
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<ProfileProvider>.value(value: profile),
        ChangeNotifierProvider<LlmConfigProvider>.value(
          value: LlmConfigProvider(profile),
        ),
      ],
      child: MaterialApp(
        theme: AppTheme.light,
        home: const Scaffold(body: ProfileScreen()),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return profile;
}

Finder _switch(String key) => find.byKey(ProfileScreen.microRequiredKey(key));

bool _on(WidgetTester tester, String key) =>
    tester.widget<Switch>(_switch(key)).value;

Future<void> _toggle(WidgetTester tester, String key) async {
  await tester.tap(_switch(key));
  await tester.pumpAndSettle();
}

Future<void> _enter(WidgetTester tester, String key, String value) async {
  await tester.enterText(
      find.byKey(ProfileScreen.microFieldKey(key)), value);
  await tester.pumpAndSettle();
}

Future<void> _save(WidgetTester tester) async {
  final button = find.widgetWithText(FilledButton, 'Save Profile');
  await tester.ensureVisible(button);
  await tester.tap(button);
  await tester.pumpAndSettle();
}

const _ironError = 'Above your daily upper limit of 45 mg';

void main() {
  testWidgets(
      'Required switches sit on goals with a value only, off by default, '
      'never on sodium, under one line of explanation', (tester) async {
    await _pumpProfile(tester);

    expect(_on(tester, 'iron_mg'), isFalse);
    expect(_switch('zinc_mg'), findsNothing);
    expect(_switch('sodium_mg'), findsNothing);
    expect(find.text('Plans must reach required goals.'), findsOneWidget);
    expect(find.textContaining('τ'), findsNothing);
    expect(find.textContaining('must-meet'), findsNothing);
  });

  testWidgets(
      'A switched-on goal is saved, a saved τ below 1 becomes 1, and clearing '
      'the goal clears Required for good', (tester) async {
    final profile = await _pumpProfile(tester);

    await _toggle(tester, 'iron_mg');
    await _save(tester);
    expect(profile.profile.micronutrientMustMeet, ['iron_mg']);
    expect(profile.profile.micronutrientWeeklyMinFraction, 1.0);

    await _enter(tester, 'iron_mg', '');
    expect(_switch('iron_mg'), findsNothing);
    await _enter(tester, 'iron_mg', '18');
    expect(_on(tester, 'iron_mg'), isFalse);
    await _save(tester);
    expect(profile.profile.micronutrientMustMeet, isEmpty);
  });

  testWidgets(
      'Changing group keeps the goals and switches of a user who has set one',
      (tester) async {
    // No goals yet, so the group's default fills the fields.
    await _pumpProfile(tester, goals: const {});
    await _toggle(tester, 'vitamin_e_mg');

    await tester.tap(find.byKey(ProfileScreen.demographicFieldKey));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Pregnancy').last);
    await tester.pumpAndSettle();

    // Pregnancy's default has no vitamin E goal; the switched one stays.
    expect(_on(tester, 'vitamin_e_mg'), isTrue);
  });

  testWidgets(
      'A required goal above the upper limit is refused on the field and not '
      'saved', (tester) async {
    final profile = await _pumpProfile(tester);

    await _enter(tester, 'iron_mg', '50');
    expect(find.text(_ironError), findsNothing); // not required yet
    await _toggle(tester, 'iron_mg');
    expect(find.text(_ironError), findsOneWidget);

    await _save(tester);
    expect(profile.profile.micronutrientMustMeet, isEmpty);
    expect(profile.profile.micronutrientGoals.ironMg, 18);

    // At the limit is allowed.
    await _enter(tester, 'iron_mg', '45');
    expect(find.text(_ironError), findsNothing);
    await _save(tester);
    expect(profile.profile.micronutrientMustMeet, ['iron_mg']);
    expect(profile.profile.micronutrientGoals.ironMg, 45);
  });

  testWidgets(
      'A requirement an older build saved for sodium is dropped on save; its '
      'goal stays', (tester) async {
    final profile =
        await _pumpProfile(tester, required: const ['sodium_mg', 'iron_mg']);

    await _save(tester);

    expect(profile.profile.micronutrientMustMeet, ['iron_mg']);
    expect(profile.profile.micronutrientGoals.sodiumMg, 1500);
  });

  testWidgets('Without a group there is no upper limit to refuse',
      (tester) async {
    await _pumpProfile(tester,
        demographic: '',
        goals: const {'iron_mg': 90},
        required: const ['iron_mg']);

    expect(_on(tester, 'iron_mg'), isTrue);
    expect(find.text(_ironError), findsNothing);
  });

  testWidgets(
      'When the limits fail to load, a notice says so and Retry checks the '
      'required goal', (tester) async {
    await _pumpProfile(tester,
        server: FakeMicronutrientDefaultsServer()..failNext = 1,
        goals: const {'iron_mg': 90},
        required: const ['iron_mg']);

    expect(find.byKey(ProfileScreen.microLimitsErrorKey), findsOneWidget);
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();

    expect(find.byKey(ProfileScreen.microLimitsErrorKey), findsNothing);
    expect(find.text(_ironError), findsOneWidget);
  });
}
