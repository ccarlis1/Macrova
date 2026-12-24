import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/micronutrient_defaults.dart';
import '../models/micronutrient_metadata.dart';
import '../models/user_profile.dart';
import '../features/agent/llm_config_provider.dart';
import '../providers/profile_provider.dart';
import '../theme/tokens.dart';
import '../widgets/macrova_chip.dart';
import '../widgets/section_header.dart';
import '../widgets/segmented_control.dart';

class ProfileScreen extends StatefulWidget {
  const ProfileScreen({super.key});

  // BE-20 micronutrient-default widgets.
  static const microDefaultsLoadingKey = Key('micronutrient_defaults_loading');
  static const microDefaultsErrorKey = Key('micronutrient_defaults_error');
  static const microDefaultsRetryKey = Key('micronutrient_defaults_retry');
  static const microDefaultsLeftOutKey = Key('micronutrient_defaults_left_out');
  static const microTauFieldKey = Key('micronutrient_tau_field');
  static const demographicFieldKey = Key('profile_demographic_field');

  /// Key of the goal field for nutrient [key] (e.g. `vitamin_c_mg`).
  static Key microFieldKey(String key) => Key('micronutrient_goal_$key');
  static Key microMustMeetKey(String key) =>
      Key('micronutrient_must_meet_$key');

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  final _formKey = GlobalKey<FormState>();

  // Macro ratios
  final _proteinPctCtrl = TextEditingController();
  final _carbsPctCtrl = TextEditingController();
  final _fatPctCtrl = TextEditingController();
  final _totalCaloriesCtrl = TextEditingController();

  // Manual macro inputs
  final _caloriesCtrl = TextEditingController();
  final _proteinGCtrl = TextEditingController();
  final _carbsGCtrl = TextEditingController();
  final _fatGMinCtrl = TextEditingController();
  final _fatGMaxCtrl = TextEditingController();

  /// Keys match `MicronutrientProfile` / YAML `micronutrient_goals`.
  late final Map<String, TextEditingController> _microCtrls;

  final _micronutrientTauCtrl = TextEditingController();
  /// Nutrients flagged must-meet. A flag without a goal is not saved.
  final Set<String> _microMustMeet = {};

  // API keys
  final _ingredientApiKeyCtrl = TextEditingController();
  final _llmApiKeyCtrl = TextEditingController();

  // Allergy input
  final _allergyCtrl = TextEditingController();

  bool _calorieDeficitMode = false;
  final _maxDailyCaloriesCtrl = TextEditingController();
  String _demographicGroup = '';
  List<String> _allergies = [];
  String _llmProvider = 'openai_compatible';

  bool _initialized = false;

  /// True while the micronutrient fields hold a server default the user
  /// hasn't edited since (BE-20). Such fields may be replaced by another
  /// demographic's default; a user's own goals never are.
  bool _microFromDefault = false;

  /// The default last filled into the fields, for the left-out line.
  MicronutrientDefaults? _appliedDefault;

  /// "Not set" plus the demographics the server has UL data for (BE-17).
  static const _demographicOptions = [
    '',
    ...UserProfile.supportedDemographics,
  ];

  static const _demographicLabels = {
    '': 'Not set',
    'adult_male': 'Adult Male (19-50)',
    'adult_female': 'Adult Female (19-50)',
    'pregnancy': 'Pregnancy',
    'lactation': 'Lactation',
  };

  static const int _vitaminCount = 12;
  static const int _mineralCount = 10;

  @override
  void initState() {
    super.initState();
    _microCtrls = {
      for (final e in kMicronutrientsInDisplayOrder)
        e.key: TextEditingController(),
    };
    _caloriesCtrl.addListener(_recomputeDerivedCarbs);
    _proteinGCtrl.addListener(_recomputeDerivedCarbs);
    _fatGMinCtrl.addListener(_recomputeDerivedCarbs);
    _fatGMaxCtrl.addListener(_recomputeDerivedCarbs);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_initialized) {
      _loadFromProvider();
      _initialized = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        _maybeApplyDefault();
        final err = UserProfile.macroTargetsErrorFor(
          double.tryParse(_caloriesCtrl.text.trim()) ?? 0,
          double.tryParse(_proteinGCtrl.text.trim()) ?? 0,
          double.tryParse(_fatGMinCtrl.text.trim()) ?? 0,
          double.tryParse(_fatGMaxCtrl.text.trim()) ?? 0,
        );
        if (err != null) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Invalid macro targets: $err')),
          );
        }
      });
    }
  }

  void _loadFromProvider() {
    final profile = context.read<ProfileProvider>().profile;
    _proteinPctCtrl.text = profile.proteinPct.toStringAsFixed(0);
    _carbsPctCtrl.text = profile.carbsPct.toStringAsFixed(0);
    _fatPctCtrl.text = profile.fatPct.toStringAsFixed(0);
    _totalCaloriesCtrl.text = profile.calories.toStringAsFixed(0);
    _caloriesCtrl.text = profile.calories.toStringAsFixed(0);
    _proteinGCtrl.text = profile.proteinG.toStringAsFixed(0);
    _fatGMinCtrl.text = profile.fatGMin.toStringAsFixed(0);
    _fatGMaxCtrl.text = profile.fatGMax.toStringAsFixed(0);
    _recomputeDerivedCarbs();
    final microJson = profile.micronutrientGoals.toJson();
    for (final e in kMicronutrientsInDisplayOrder) {
      final v = (microJson[e.key] as num?)?.toDouble() ?? 0;
      _microCtrls[e.key]!.text = _nonZeroNum(v);
    }
    _micronutrientTauCtrl.text =
        _formatDecimal(profile.micronutrientWeeklyMinFraction);
    _microMustMeet
      ..clear()
      ..addAll(profile.micronutrientMustMeet);
    _ingredientApiKeyCtrl.text = profile.ingredientApiKey;
    _llmApiKeyCtrl.text = profile.llmApiKey;
    final prov = profile.llmProvider.trim().toLowerCase();
    _llmProvider = LlmConfigProvider.supportedProviderIds.contains(prov)
        ? prov
        : 'openai_compatible';
    _calorieDeficitMode = profile.calorieDeficitMode;
    _maxDailyCaloriesCtrl.text = profile.maxDailyCalories?.toString() ?? '';
    _demographicGroup =
        UserProfile.normalizeDemographic(profile.demographicGroup);
    _allergies = List.from(profile.allergies);
    _microFromDefault = false;
    _appliedDefault = null;
  }

  /// No goal field holds a positive number: the user has no goals of their own.
  bool _microGoalsEmpty() => _microCtrls.values
      .every((c) => (double.tryParse(c.text.trim()) ?? 0) <= 0);

  /// The default may fill the fields: they are empty, or hold an unedited
  /// default. Goals the user entered (or saved) are never replaced.
  bool _canApplyDefault() => _microFromDefault || _microGoalsEmpty();

  /// Fills the goal fields and τ with the selected demographic's server
  /// default (BE-20) when [_canApplyDefault]. "Not set" fetches nothing and
  /// leaves the fields as they are. Nothing is saved until the user saves.
  Future<void> _maybeApplyDefault() async {
    final demographic = _demographicGroup;
    if (demographic.isEmpty || !_canApplyDefault()) return;
    final defaults = await context
        .read<ProfileProvider>()
        .loadMicronutrientDefaults(demographic);
    // Re-check: the user may have picked another demographic or started
    // typing goals while the request ran.
    if (!mounted ||
        defaults == null ||
        _demographicGroup != demographic ||
        !_canApplyDefault()) {
      return;
    }
    setState(() {
      for (final e in kMicronutrientsInDisplayOrder) {
        _microCtrls[e.key]!.text = _nonZeroNum(defaults.goals[e.key] ?? 0);
      }
      _micronutrientTauCtrl.text = _formatDecimal(defaults.weeklyMinFraction);
      _microFromDefault = true;
      _appliedDefault = defaults;
    });
  }

  /// A goal or τ was typed: the fields are the user's own from now on.
  void _onMicroEdited(String _) {
    setState(() => _microFromDefault = false);
  }

  void _recomputeDerivedCarbs() {
    final calories = double.tryParse(_caloriesCtrl.text.trim());
    final protein = double.tryParse(_proteinGCtrl.text.trim());
    final fatMin = double.tryParse(_fatGMinCtrl.text.trim());
    final fatMax = double.tryParse(_fatGMaxCtrl.text.trim());
    if (calories == null || protein == null || fatMin == null || fatMax == null) {
      return;
    }
    final carbs = UserProfile.deriveCarbsG(calories, protein, fatMin, fatMax);
    final text = carbs.isNaN ? '—' : carbs.toStringAsFixed(1);
    if (_carbsGCtrl.text != text) {
      _carbsGCtrl.text = text;
    }
  }

  String _nonZeroNum(double v) {
    if (v <= 0) return '';
    if (v == v.roundToDouble()) return v.round().toString();
    return _formatDecimal(v);
  }

  String _formatDecimal(double v) {
    final s = v.toStringAsFixed(4).replaceFirst(RegExp(r'\.?0+$'), '');
    return s.isEmpty ? '0' : s;
  }

  @override
  void dispose() {
    _proteinPctCtrl.dispose();
    _carbsPctCtrl.dispose();
    _fatPctCtrl.dispose();
    _totalCaloriesCtrl.dispose();
    _caloriesCtrl.dispose();
    _proteinGCtrl.dispose();
    _carbsGCtrl.dispose();
    _fatGMinCtrl.dispose();
    _fatGMaxCtrl.dispose();
    for (final c in _microCtrls.values) {
      c.dispose();
    }
    _micronutrientTauCtrl.dispose();
    _ingredientApiKeyCtrl.dispose();
    _llmApiKeyCtrl.dispose();
    _allergyCtrl.dispose();
    _maxDailyCaloriesCtrl.dispose();
    super.dispose();
  }

  void _calculateFromRatios() {
    final calories = double.tryParse(_totalCaloriesCtrl.text.trim()) ?? 0;
    final pPct = double.tryParse(_proteinPctCtrl.text.trim()) ?? 0;
    final fPct = double.tryParse(_fatPctCtrl.text.trim()) ?? 0;

    setState(() {
      _caloriesCtrl.text = calories.toStringAsFixed(0);
      _proteinGCtrl.text = (calories * pPct / 100 / 4).toStringAsFixed(0);
      final fatMid = (calories * fPct / 100 / 9);
      final fatMidStr = fatMid.toStringAsFixed(0);
      _fatGMinCtrl.text = fatMidStr;
      _fatGMaxCtrl.text = fatMidStr;
      // Carbs are derived from calories/protein/fat (listener updates the field).
    });
  }

  void _addAllergy() {
    final text = _allergyCtrl.text.trim();
    if (text.isNotEmpty && !_allergies.contains(text)) {
      setState(() {
        _allergies.add(text);
        _allergyCtrl.clear();
      });
    }
  }

  void _removeAllergy(String allergy) {
    setState(() => _allergies.remove(allergy));
  }

  Map<String, String> _microRawFromControllers() => {
        for (final e in kMicronutrientsInDisplayOrder)
          e.key: _microCtrls[e.key]!.text,
      };

  UserProfile _buildProfile() {
    final tau =
        double.tryParse(_micronutrientTauCtrl.text.trim()) ?? 1.0;
    final fatMin = double.tryParse(_fatGMinCtrl.text.trim()) ?? 60;
    final fatMax = double.tryParse(_fatGMaxCtrl.text.trim()) ?? 74;
    final calories = double.tryParse(_caloriesCtrl.text.trim()) ?? 2000;
    final proteinG = double.tryParse(_proteinGCtrl.text.trim()) ?? 150;
    final carbsG = UserProfile.deriveCarbsG(calories, proteinG, fatMin, fatMax);
    return UserProfile(
      calories: calories,
      proteinG: proteinG,
      carbsG: carbsG.isNaN ? 0 : carbsG,
      fatGMin: fatMin,
      fatGMax: fatMax,
      proteinPct: double.tryParse(_proteinPctCtrl.text.trim()) ?? 30,
      carbsPct: double.tryParse(_carbsPctCtrl.text.trim()) ?? 40,
      fatPct: double.tryParse(_fatPctCtrl.text.trim()) ?? 30,
      maxDailyCalories: _calorieDeficitMode
          ? int.tryParse(_maxDailyCaloriesCtrl.text.trim())
          : null,
      demographicGroup: _demographicGroup,
      allergies: List.from(_allergies),
      micronutrientGoals: MicronutrientGoals.fromStringMap(_microRawFromControllers()),
      micronutrientWeeklyMinFraction: tau.clamp(1e-6, 1.0),
      micronutrientMustMeet: [
        for (final e in kMicronutrientsInDisplayOrder)
          if (_microMustMeet.contains(e.key) && _hasMicroGoal(e.key)) e.key,
      ],
      ingredientApiKey: _ingredientApiKeyCtrl.text.trim(),
      llmApiKey: _llmApiKeyCtrl.text.trim(),
      llmProvider: _llmProvider,
    );
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate()) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Fix the highlighted fields before saving.'),
          ),
        );
      }
      return;
    }
    final profileProv = context.read<ProfileProvider>();
    final llmGate = context.read<LlmConfigProvider>();
    final previous = profileProv.profile;
    final profile = _buildProfile();
    await profileProv.saveProfile(profile);
    if (previous.llmApiKey != profile.llmApiKey ||
        previous.llmProvider != profile.llmProvider) {
      llmGate.onCredentialsChanged();
    }
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Profile saved')),
      );
    }
  }

  Future<void> _validateLlm() async {
    if (!_formKey.currentState!.validate()) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Fix the highlighted fields before validating.'),
          ),
        );
      }
      return;
    }
    final profile = _buildProfile();
    final profileProv = context.read<ProfileProvider>();
    final gate = context.read<LlmConfigProvider>();
    await profileProv.saveProfile(profile);
    await gate.validate();
    if (!mounted) return;
    final msg = gate.llmReady
        ? 'LLM credentials validated for this device.'
        : (gate.lastValidationError ?? 'Validation did not complete.');
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
  }

  void _cancel() {
    setState(() {
      _initialized = false;
    });
    _loadFromProvider();
    setState(() {
      _initialized = true;
    });
    _maybeApplyDefault();
  }

  String? _requiredNumber(String? value) {
    if (value == null || value.trim().isEmpty) return 'Required';
    if (double.tryParse(value.trim()) == null) return 'Enter a valid number';
    return null;
  }

  String? _macroTargetsValidator(String? _) {
    final required = _requiredNumber(_caloriesCtrl.text) ??
        _requiredNumber(_proteinGCtrl.text) ??
        _requiredNumber(_fatGMinCtrl.text) ??
        _requiredNumber(_fatGMaxCtrl.text);
    if (required != null) return null; // field-level required handles empties
    return UserProfile.macroTargetsErrorFor(
      double.parse(_caloriesCtrl.text.trim()),
      double.parse(_proteinGCtrl.text.trim()),
      double.parse(_fatGMinCtrl.text.trim()),
      double.parse(_fatGMaxCtrl.text.trim()),
    );
  }

  String? _maxDailyCaloriesValidator(String? value) {
    if (!_calorieDeficitMode) return null;
    if (value == null || value.trim().isEmpty) return 'Required';
    final v = int.tryParse(value.trim());
    if (v == null) return 'Enter a whole number';
    if (v <= 0) return 'Must be greater than 0';
    return null;
  }

  String? _tauValidator(String? value) {
    if (value == null || value.trim().isEmpty) return 'Required';
    final v = double.tryParse(value.trim());
    if (v == null) return 'Enter a valid number';
    if (v <= 0 || v > 1) return 'Use a value between 0 and 1 (exclusive of 0)';
    return null;
  }

  Widget _microRow(List<MicronutrientFieldDisplay> fields) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(child: _microField(fields[0])),
        const SizedBox(width: MacrovaSpacing.md),
        Expanded(
          child: fields.length > 1
              ? _microField(fields[1])
              : const SizedBox(),
        ),
      ],
    );
  }

  bool _hasMicroGoal(String key) =>
      (double.tryParse(_microCtrls[key]!.text.trim()) ?? 0) > 0;

  Widget _microField(MicronutrientFieldDisplay m) {
    final hasGoal = _hasMicroGoal(m.key);
    final mustMeet = hasGoal && _microMustMeet.contains(m.key);
    return TextFormField(
      key: ProfileScreen.microFieldKey(m.key),
      controller: _microCtrls[m.key],
      decoration: InputDecoration(
        labelText: m.label,
        suffixText: m.unit,
        suffixIcon: !hasGoal
            ? null
            : IconButton(
                key: ProfileScreen.microMustMeetKey(m.key),
                isSelected: mustMeet,
                icon: const Icon(Icons.flag_outlined),
                selectedIcon: Icon(
                  Icons.flag,
                  color: Theme.of(context).colorScheme.primary,
                ),
                tooltip: mustMeet
                    ? '${m.label} is must-meet. Tap to make it a goal'
                    : 'Make ${m.label} must-meet',
                onPressed: () => setState(() => mustMeet
                    ? _microMustMeet.remove(m.key)
                    : _microMustMeet.add(m.key)),
              ),
      ),
      keyboardType: const TextInputType.numberWithOptions(decimal: true),
      onChanged: _onMicroEdited,
    );
  }

  /// Loading hint, fetch-failure notice with Retry, and the left-out line for
  /// the server default (BE-20). Empty when none applies.
  List<Widget> _microDefaultStatus(MacrovaTokens tokens) {
    final provider = context.watch<ProfileProvider>();
    final d = _demographicGroup;
    final label = _demographicLabels[d] ?? d;
    final caption = MacrovaTypography.caption(tokens.inkTertiary);
    final out = <Widget>[];
    if (d.isNotEmpty && _canApplyDefault()) {
      if (provider.micronutrientDefaultsLoading(d)) {
        out.add(Text(
          'Loading the default goals for $label…',
          key: ProfileScreen.microDefaultsLoadingKey,
          style: caption,
        ));
      } else {
        final error = provider.micronutrientDefaultsError(d);
        if (error != null) {
          out.add(Row(
            key: ProfileScreen.microDefaultsErrorKey,
            children: [
              Expanded(
                child: Text(
                  'Couldn\'t load the default goals for $label, so your '
                  'goals are unchanged. $error',
                  style: caption,
                ),
              ),
              const SizedBox(width: MacrovaSpacing.sm),
              TextButton(
                key: ProfileScreen.microDefaultsRetryKey,
                onPressed: _maybeApplyDefault,
                child: const Text('Retry'),
              ),
            ],
          ));
        }
      }
    }
    final applied = _appliedDefault;
    if (applied != null) {
      final appliedLabel =
          _demographicLabels[applied.demographic] ?? applied.demographic;
      final leftOut = applied.leftOut.map(micronutrientLabelForKey).toList();
      final text = leftOut.isEmpty
          ? 'Started from the default goals for $appliedLabel. '
              'Every value can be changed.'
          : 'Started from the default goals for $appliedLabel. Left out: '
              '${leftOut.join(', ')}, because the sample recipes can\'t meet '
              '${leftOut.length == 1 ? 'it' : 'them'} at the full weekly '
              'target. To add '
              '${leftOut.length == 1 ? 'it' : 'one'} back, enter a value. '
              'Every value can be changed.';
      out.add(Text(
        text,
        key: ProfileScreen.microDefaultsLeftOutKey,
        style: caption,
      ));
    }
    return [
      for (final w in out) ...[w, const SizedBox(height: MacrovaSpacing.sm)],
    ];
  }

  Widget _microSection(String title, List<MicronutrientFieldDisplay> items) {
    final rows = <Widget>[];
    for (var i = 0; i < items.length; i += 2) {
      rows.add(
        _microRow(items.sublist(i, i + 2 > items.length ? items.length : i + 2)),
      );
      if (i + 2 < items.length) rows.add(const SizedBox(height: MacrovaSpacing.md));
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SectionHeader(title: title),
        const SizedBox(height: MacrovaSpacing.sm),
        ...rows,
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final tokens =
        Theme.of(context).extension<MacrovaTokens>() ?? MacrovaTokens.light;

    return LayoutBuilder(
      builder: (context, constraints) {
        final maxWidth = constraints.maxWidth > 600 ? 560.0 : double.infinity;

        final vitamins = kMicronutrientsInDisplayOrder.sublist(0, _vitaminCount);
        final minerals = kMicronutrientsInDisplayOrder.sublist(
          _vitaminCount,
          _vitaminCount + _mineralCount,
        );
        final other = kMicronutrientsInDisplayOrder.sublist(
          _vitaminCount + _mineralCount,
        );

        return SingleChildScrollView(
          padding: const EdgeInsets.all(MacrovaSpacing.xlAlt),
          child: Center(
            child: ConstrainedBox(
              constraints: BoxConstraints(maxWidth: maxWidth),
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Profile & Settings',
                      style: MacrovaTypography.display(tokens.inkPrimary),
                    ),
                    const SizedBox(height: MacrovaSpacing.xlAlt),

                    // Editable Nutrition Targets
                    const SectionHeader(title: 'Editable Nutrition Targets'),
                    Row(
                      children: [
                        Expanded(
                          child: TextFormField(
                            controller: _proteinPctCtrl,
                            decoration: const InputDecoration(
                              labelText: 'Protein',
                              suffixText: '%',
                            ),
                            keyboardType: TextInputType.number,
                            validator: _requiredNumber,
                          ),
                        ),
                        const SizedBox(width: MacrovaSpacing.md),
                        Expanded(
                          child: TextFormField(
                            controller: _carbsPctCtrl,
                            decoration: const InputDecoration(
                              labelText: 'Carbs',
                              suffixText: '%',
                            ),
                            keyboardType: TextInputType.number,
                            validator: _requiredNumber,
                          ),
                        ),
                        const SizedBox(width: MacrovaSpacing.md),
                        Expanded(
                          child: TextFormField(
                            controller: _fatPctCtrl,
                            decoration: const InputDecoration(
                              labelText: 'Fats',
                              suffixText: '%',
                            ),
                            keyboardType: TextInputType.number,
                            validator: _requiredNumber,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    TextFormField(
                      controller: _totalCaloriesCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Total Calories',
                        suffixText: 'kcal',
                      ),
                      keyboardType: TextInputType.number,
                      validator: _requiredNumber,
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    FilledButton.tonal(
                      onPressed: _calculateFromRatios,
                      child: const Text('Calculate from Ratios'),
                    ),
                    const SizedBox(height: MacrovaSpacing.lg),

                    // Calorie Deficit Mode
                    Text(
                      'Calorie Deficit Mode',
                      style: MacrovaTypography.label(tokens.inkPrimary),
                    ),
                    const SizedBox(height: MacrovaSpacing.xs),
                    Text(
                      'Never plan a day above this many calories',
                      style: MacrovaTypography.caption(tokens.inkTertiary),
                    ),
                    const SizedBox(height: MacrovaSpacing.sm),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: SegmentedControl<bool>(
                        value: _calorieDeficitMode,
                        onChanged: (v) =>
                            setState(() => _calorieDeficitMode = v),
                        options: const [
                          SegmentedOption(value: false, label: 'Off'),
                          SegmentedOption(value: true, label: 'On'),
                        ],
                      ),
                    ),
                    if (_calorieDeficitMode) ...[
                      const SizedBox(height: MacrovaSpacing.sm),
                      TextFormField(
                        controller: _maxDailyCaloriesCtrl,
                        decoration: const InputDecoration(
                          labelText: 'Max daily calories',
                          suffixText: 'kcal',
                        ),
                        keyboardType: TextInputType.number,
                        validator: _maxDailyCaloriesValidator,
                      ),
                    ],
                    const SizedBox(height: MacrovaSpacing.lg),

                    // Manual macro inputs
                    TextFormField(
                      controller: _caloriesCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Calories',
                        suffixText: 'kcal',
                      ),
                      keyboardType: TextInputType.number,
                      validator: (v) =>
                          _requiredNumber(v) ?? _macroTargetsValidator(v),
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    TextFormField(
                      controller: _proteinGCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Protein',
                        suffixText: 'g',
                      ),
                      keyboardType: TextInputType.number,
                      validator: (v) =>
                          _requiredNumber(v) ?? _macroTargetsValidator(v),
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    TextFormField(
                      controller: _carbsGCtrl,
                      readOnly: true,
                      decoration: const InputDecoration(
                        labelText: 'Carbs (derived)',
                        suffixText: 'g',
                        helperText:
                            'Computed from calories, protein, and fat median (fat min if needed)',
                      ),
                      keyboardType: TextInputType.number,
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    Text(
                      'Daily fat range',
                      style: MacrovaTypography.caption(tokens.inkTertiary),
                    ),
                    const SizedBox(height: MacrovaSpacing.sm),
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(
                          child: TextFormField(
                            controller: _fatGMinCtrl,
                            decoration: const InputDecoration(
                              labelText: 'Fat min',
                              suffixText: 'g',
                            ),
                            keyboardType: TextInputType.number,
                            validator: (v) =>
                                _requiredNumber(v) ?? _macroTargetsValidator(v),
                          ),
                        ),
                        const SizedBox(width: MacrovaSpacing.md),
                        Expanded(
                          child: TextFormField(
                            controller: _fatGMaxCtrl,
                            decoration: const InputDecoration(
                              labelText: 'Fat max',
                              suffixText: 'g',
                            ),
                            keyboardType: TextInputType.number,
                            validator: (v) =>
                                _requiredNumber(v) ?? _macroTargetsValidator(v),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: MacrovaSpacing.xlAlt),

                    // User Demographics
                    const SectionHeader(title: 'User Demographics'),
                    DropdownButtonFormField<String>(
                      key: ProfileScreen.demographicFieldKey,
                      initialValue: _demographicGroup,
                      decoration: const InputDecoration(
                        labelText: 'Demographic Group',
                      ),
                      items: _demographicOptions
                          .map((v) => DropdownMenuItem(
                                value: v,
                                child: Text(_demographicLabels[v] ?? v),
                              ))
                          .toList(),
                      onChanged: (v) {
                        setState(() => _demographicGroup = v ?? '');
                        _maybeApplyDefault();
                      },
                    ),
                    const SizedBox(height: MacrovaSpacing.xs),
                    Text(
                      'Plans enforce this group\'s daily Upper Limits (UL) for micronutrients. '
                      'If you have no micronutrient goals yet, they start from '
                      'this group\'s defaults. '
                      'Teen, child and 51+ groups have no reference data yet.',
                      style: MacrovaTypography.caption(tokens.inkTertiary),
                    ),
                    const SizedBox(height: MacrovaSpacing.xlAlt),

                    // Allergies & Dietary Restrictions
                    const SectionHeader(
                        title: 'Allergies & Dietary Restrictions'),
                    Row(
                      children: [
                        Expanded(
                          child: TextFormField(
                            controller: _allergyCtrl,
                            decoration: const InputDecoration(
                              hintText: 'Type allergy or restriction...',
                            ),
                            onFieldSubmitted: (_) => _addAllergy(),
                          ),
                        ),
                        const SizedBox(width: MacrovaSpacing.sm),
                        FilledButton.tonal(
                          onPressed: _addAllergy,
                          child: const Text('Add'),
                        ),
                      ],
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    if (_allergies.isEmpty)
                      Text(
                        'No allergies added - meal plans will consider all ingredients',
                        style: MacrovaTypography.caption(tokens.inkTertiary),
                      )
                    else
                      Wrap(
                        spacing: MacrovaSpacing.sm,
                        runSpacing: MacrovaSpacing.xs,
                        children: _allergies
                            .map((a) => MacrovaChip(
                                  label: a,
                                  variant: MacrovaChipVariant.removable,
                                  onRemove: () => _removeAllergy(a),
                                ))
                            .toList(),
                      ),
                    const SizedBox(height: MacrovaSpacing.xlAlt),

                    // Micronutrient Goals (parity with config/user_profile.yaml)
                    const SectionHeader(title: 'Micronutrient Goals (daily)'),
                    Text(
                      'Plans get as close to these as they can and list any '
                      'shortfall. Flag a goal to make it must-meet: the plan '
                      'then fails rather than miss it.',
                      style: MacrovaTypography.caption(tokens.inkTertiary),
                    ),
                    const SizedBox(height: MacrovaSpacing.sm),
                    ..._microDefaultStatus(tokens),
                    const SizedBox(height: MacrovaSpacing.lg),
                    _microSection('Vitamins', vitamins),
                    const SizedBox(height: MacrovaSpacing.xl),
                    _microSection('Minerals', minerals),
                    const SizedBox(height: MacrovaSpacing.xl),
                    _microSection('Other', other),
                    const SizedBox(height: MacrovaSpacing.lg),
                    TextFormField(
                      key: ProfileScreen.microTauFieldKey,
                      controller: _micronutrientTauCtrl,
                      onChanged: _onMicroEdited,
                      decoration: const InputDecoration(
                        labelText: 'Must-meet weekly min fraction (τ)',
                      ),
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                      ),
                      validator: _tauValidator,
                    ),
                    const SizedBox(height: MacrovaSpacing.xlAlt),

                    // API Configuration
                    const SectionHeader(title: 'API Configuration'),
                    TextFormField(
                      controller: _ingredientApiKeyCtrl,
                      decoration: const InputDecoration(
                        labelText: 'Ingredient API Key',
                      ),
                      obscureText: true,
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    TextFormField(
                      controller: _llmApiKeyCtrl,
                      decoration: const InputDecoration(
                        labelText: 'LLM API Key (reference only)',
                      ),
                      obscureText: true,
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    DropdownButtonFormField<String>(
                      initialValue: _llmProvider,
                      isExpanded: true,
                      decoration: const InputDecoration(
                        labelText: 'LLM provider',
                      ),
                      items: [
                        for (final e in LlmConfigProvider.supportedProviders)
                          DropdownMenuItem(
                            value: e.$1,
                            child: Text(e.$2),
                          ),
                      ],
                      onChanged: (v) =>
                          setState(() => _llmProvider = v ?? 'openai_compatible'),
                    ),
                    const SizedBox(height: MacrovaSpacing.md),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: FilledButton.tonalIcon(
                        onPressed: context.watch<LlmConfigProvider>().validating
                            ? null
                            : _validateLlm,
                        icon: context.watch<LlmConfigProvider>().validating
                            ? const SizedBox(
                                width: 18,
                                height: 18,
                                child:
                                    CircularProgressIndicator(strokeWidth: 2),
                              )
                            : const Icon(Icons.verified_outlined),
                        label: Text(
                          context.watch<LlmConfigProvider>().validating
                              ? 'Validating…'
                              : 'Validate LLM setup',
                        ),
                      ),
                    ),
                    const SizedBox(height: MacrovaSpacing.xxl),

                    // Action buttons
                    Row(
                      mainAxisAlignment: MainAxisAlignment.end,
                      children: [
                        OutlinedButton(
                          onPressed: _cancel,
                          child: const Text('Cancel'),
                        ),
                        const SizedBox(width: MacrovaSpacing.md),
                        FilledButton(
                          onPressed: _save,
                          child: const Text('Save Profile'),
                        ),
                      ],
                    ),
                    const SizedBox(height: MacrovaSpacing.xlAlt),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
