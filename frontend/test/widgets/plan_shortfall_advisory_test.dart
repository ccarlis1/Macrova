import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:macrova/features/agent/llm_config_provider.dart';
import 'package:macrova/models/models.dart';
import 'package:macrova/providers/ingredient_provider.dart';
import 'package:macrova/providers/meal_plan_provider.dart';
import 'package:macrova/providers/profile_provider.dart';
import 'package:macrova/providers/recipe_builder_coordinator.dart';
import 'package:macrova/providers/recipe_provider.dart';
import 'package:macrova/screens/meal_plan_view_screen.dart';
import 'package:macrova/screens/today_screen.dart';
import 'package:macrova/theme/app_theme.dart';
import 'package:macrova/widgets/advisory_card.dart';
import 'package:macrova/widgets/app_shell.dart';
import 'package:macrova/widgets/micronutrient_bar.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

// The one-line shortfall advisory: nutrients under 90% of their goal, and the
// way from it to Plan totals.

Map<String, dynamic> _short(String nutrient, double fraction) => {
      'nutrient': nutrient,
      'achieved': fraction * 100,
      'min_req': 0.0,
      'full_req': 100.0,
      'fraction_of_full': fraction,
      'must_meet': false,
    };

MealPlan _plan(List<Map<String, dynamic>> deficits) =>
    MealPlan.fromPlanApiV1Response({
      'success': true,
      'plan_status': 'success',
      'days': 1,
      'daily_plans': [
        {
          'day': 1,
          'meals': [
            {
              'meal_type': 'Breakfast',
              'name': 'Oatmeal',
              'recipe_id': 'r1',
              'nutrition': {
                'calories': 300,
                'protein_g': 10,
                'fat_g': 5,
                'carbs_g': 50,
              },
              'busyness_level': 2,
              'ingredients': ['oats'],
            },
          ],
          'totals': {
            'calories': 300,
            'protein_g': 10,
            'fat_g': 5,
            'carbs_g': 50,
            'micronutrients': {'iron_mg': 16.1},
          },
        },
      ],
      'goals': {
        'daily_calories': 2000,
        'daily_protein_g': 150,
        'daily_fat_g_min': 60,
        'daily_fat_g_max': 80,
        'daily_carbs_g': 200,
      },
      'warnings': {'micronutrient_soft_deficit': deficits},
      'report': {'failures': <dynamic>[]},
    });

Future<void> _pump(
  WidgetTester tester,
  Widget home,
  MealPlan plan, {
  double width = 1000,
  double height = 700,
}) async {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  SharedPreferences.setMockInitialValues({
    'user_profile': jsonEncode({
      'micronutrient_goals': {'iron_mg': 18},
    }),
  });
  final profile = ProfileProvider();
  await profile.load();
  await tester.pumpWidget(
    MultiProvider(
      providers: [
        ChangeNotifierProvider<ProfileProvider>.value(value: profile),
        ChangeNotifierProvider(create: (_) => LlmConfigProvider(profile)),
        ChangeNotifierProvider(
            create: (_) => MealPlanProvider()..applyPlanResult(plan)),
        ChangeNotifierProvider(
            create: (_) => RecipeProvider(recipeListFn: () async => [])),
        ChangeNotifierProvider(create: (_) => IngredientProvider()),
        ChangeNotifierProvider(create: (_) => RecipeBuilderCoordinator()),
      ],
      child: MaterialApp(theme: AppTheme.light, home: home),
    ),
  );
  await tester.pumpAndSettle();
}

/// The nutrient totals are scrolled into view, at the top of the screen.
void _expectAtTop(WidgetTester tester) {
  expect(find.byType(MicronutrientBar), findsOneWidget);
  final top = tester.getTopLeft(find.text('Micronutrient Targets')).dy;
  expect(top, inInclusiveRange(0, 100));
}

void main() {
  group('shortfall line', () {
    String? line(List<Map<String, dynamic>> deficits) =>
        lowNutrientSentence(_plan(deficits).lowNutrients);

    test('names what is under 90%, shortest first', () {
      expect(
        line([_short('potassium_mg', 0.7), _short('vitamin_e_mg', 0.4)]),
        'This plan is low in vitamin E and potassium.',
      );
    });

    test('names up to three, then counts the rest', () {
      expect(
        line([
          _short('b1_thiamine_mg', 0.1),
          _short('omega_3_g', 0.2),
          _short('fiber_g', 0.3),
          _short('iron_mg', 0.4),
          _short('zinc_mg', 0.5),
        ]),
        'This plan is low in B1 thiamine, omega-3, fiber and 2 more.',
      );
    });

    test('is absent from 90% up, and sodium is never short', () {
      final plan =
          _plan([_short('iron_mg', 0.9), _short('sodium_mg', 0.1)]);
      expect(plan.lowNutrients, isEmpty);
      expect(plan.hasAdvisories, isFalse);
    });

    test('survives the sync-warning copy', () {
      final plan = _plan([_short('iron_mg', 0.5)]).withSyncWarnings(['x']);
      expect(plan.lowNutrients, ['iron_mg']);
    });
  });

  for (final screen in <String, Widget>{
    'Today': const Scaffold(body: TodayScreen()),
    'Meal Plan View': const Scaffold(body: MealPlanViewScreen()),
  }.entries) {
    testWidgets('${screen.key} shows one line under 90% and none otherwise',
        (tester) async {
      await _pump(tester, screen.value, _plan([_short('iron_mg', 0.89)]));
      expect(find.text('This plan is low in iron.'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
      await _pump(tester, screen.value, _plan([_short('iron_mg', 0.95)]));
      expect(find.byType(AdvisoryCard), findsNothing);
    });
  }

  testWidgets('The line opens Plan totals from Today', (tester) async {
    // A short window, so the totals are off screen until scrolled to.
    await _pump(tester, const AppShell(), _plan([_short('iron_mg', 0.894)]),
        width: 500, height: 420);

    final line = find.text('This plan is low in iron.');
    await tester.ensureVisible(line);
    await tester.tap(line);
    await tester.pumpAndSettle();

    _expectAtTop(tester);
    // 16.1 of 18 mg reads as short, not rounded up to 90%.
    expect(find.text('89% RDA'), findsOneWidget);
  });

  testWidgets('The line leaves the calendar for Plan totals', (tester) async {
    await _pump(tester, const Scaffold(body: MealPlanViewScreen()),
        _plan([_short('iron_mg', 0.5)]),
        height: 320);
    await tester.tap(find.text('Calendar'));
    await tester.pumpAndSettle();
    expect(find.byType(MicronutrientBar), findsNothing);

    final line = find.text('This plan is low in iron.');
    await tester.ensureVisible(line);
    await tester.tap(line);
    await tester.pumpAndSettle();

    _expectAtTop(tester);
  });
}
