import 'package:flutter/material.dart';

import '../models/models.dart';
import 'advisory_card.dart';

/// The advisories of a successful [plan] (Today and Meal Plan View). The
/// shortfall line opens Plan totals through [onOpenPlanTotals].
Widget planAdvisoriesCard(
  MealPlan plan, {
  required VoidCallback onOpenPlanTotals,
}) =>
    AdvisoryCard(
      variant: AdvisoryVariant.warn,
      title: 'Plan generated with advisories',
      description: plan.warnings.join('\n'),
      linkText: lowNutrientSentence(plan.lowNutrients),
      onLinkTap: onOpenPlanTotals,
    );
