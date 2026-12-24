import 'package:flutter_test/flutter_test.dart';
import 'package:macrova/models/models.dart';
import 'package:macrova/models/user_profile.dart';

PlanRequest _request(List<String> mustMeet) => PlanRequest(
      dailyCalories: 2000,
      dailyProteinG: 150,
      dailyFatGMin: 50,
      dailyFatGMax: 70,
      micronutrientGoals: const {'iron_mg': 18, 'fiber_g': 30},
      micronutrientMustMeet: mustMeet,
    );

void main() {
  group('PlanRequest.micronutrient_must_meet', () {
    test('Given none, When serialized, Then the key is omitted', () {
      expect(_request(const []).toJson().containsKey('micronutrient_must_meet'),
          isFalse);
    });

    test('Given a nutrient, When serialized, parsed or copied, Then it is kept',
        () {
      final request = _request(const ['iron_mg']);
      expect(request.toJson()['micronutrient_must_meet'], ['iron_mg']);
      expect(PlanRequest.fromJson(request.toJson()).micronutrientMustMeet,
          ['iron_mg']);
      expect(request.withPlanningMode('assisted').micronutrientMustMeet,
          ['iron_mg']);
    });
  });

  group('UserProfile.micronutrientMustMeet', () {
    const profile = UserProfile(
      micronutrientGoals: MicronutrientGoals(ironMg: 18),
      micronutrientMustMeet: ['zinc_mg', 'iron_mg'],
    );

    test('Given an entry without a goal, Then only entries with one are sent',
        () => expect(profile.planMicronutrientMustMeet, ['iron_mg']));

    test('Given a profile saved before the field, Then every goal is soft', () {
      final json = profile.toJson()..remove('micronutrient_must_meet');
      expect(UserProfile.fromJson(json).micronutrientMustMeet, isEmpty);
      expect(UserProfile.fromJson(profile.toJson()).micronutrientMustMeet,
          ['zinc_mg', 'iron_mg']);
    });
  });

  test('Soft-deficit warning is worded as a goal, not a floor', () {
    final lines = formatPlanApiWarnings({
      'micronutrient_soft_deficit': [
        {'nutrient': 'iron_mg', 'achieved': 27.0, 'min_req': 0.0,
          'full_req': 54.0, 'fraction_of_full': 0.5, 'must_meet': false},
      ],
    });
    expect(lines.first, 'Below your full micronutrient goals over this plan:');
    expect(lines[1], contains('of the goal'));
  });
}
