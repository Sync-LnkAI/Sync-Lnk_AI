import 'package:material_ui/material_ui.dart';

import '../config/app_config.dart';
import '../models/real_estate_response.dart';
import '../services/calculation_case_api_service.dart';
import '../services/real_estate_api_service.dart';
import '../services/user_settings_api_service.dart';
import '../theme/app_color_theme.dart';
import '../services/normal_chat_api_service.dart';

class RealEstateChatScreen extends StatefulWidget {
  const RealEstateChatScreen({super.key});

  @override
  State<RealEstateChatScreen> createState() => _RealEstateChatScreenState();
}

class _RealEstateChatScreenState extends State<RealEstateChatScreen> {
  final _controller = TextEditingController();
  final _scrollController = ScrollController();
  final _messages = <String>[];
  final _previousArguments = <String, dynamic>{};
  final _api = RealEstateApiService(baseUrl: AppConfig.apiBaseUrl);
  final _caseApi = CalculationCaseApiService(baseUrl: AppConfig.apiBaseUrl);
  final _settingsApi = UserSettingsApiService(baseUrl: AppConfig.apiBaseUrl);
  final _normalChatApi = NormalChatApiService(baseUrl: AppConfig.apiBaseUrl);

  String _themeColor = 'パステル';
  String _conciergeName = 'コンシェルジュ';
  String _userName = 'ユーザー';
  String _userHonorific = 'さん';
  AppColorTheme get _colorTheme => AppColorTheme.fromName(_themeColor);
  String get _displayUserName =>
      _userHonorific == '（呼び捨て/なし）' ? _userName : '$_userName$_userHonorific';

  bool _calculationPending = false;
  bool _isLoading = false;
  String? _lastFailedInput;
  String? _lastSuccessfulResultMessage;
  String? _lastMissingFieldsMessage;

  List<Map<String, dynamic>> _caseCandidates = [];
  String? _pendingCaseInput;
  bool _selectingCase = false;
  String? _activeCaseId;
  String? _activeCaseName;
  bool _creatingNewCase = false;

  @override
  void initState() {
    super.initState();
    _loadUserSettings();
  }

  Future<void> _loadUserSettings() async {
    try {
      final settings = await _settingsApi.getSettings();
      if (!mounted) return;

      setState(() {
        _themeColor = settings['theme_color']?.toString() ?? 'パステル';
        _conciergeName = settings['concierge_name']?.toString() ?? 'コンシェルジュ';
        _userName = settings['user_name']?.toString() ?? 'ユーザー';
        _userHonorific = settings['user_honorific']?.toString() ?? 'さん';
      });
    } catch (error) {
      debugPrint('ユーザー設定取得エラー: $error');
    }
  }

  Future<void> _scrollToBottom() async {
    await Future<void>.delayed(const Duration(milliseconds: 100));

    if (!mounted || !_scrollController.hasClients) return;

    await _scrollController.animateTo(
      0,
      duration: const Duration(milliseconds: 300),
      curve: Curves.easeOut,
    );
  }

  bool _containsRealEstateSaleHint(String text) {
    const keywords = {
      '不動産売却',
      '売却計算',
      '売却試算',
      '売却シミュレーション',
      '売却価格',
      '売却予定額',
      '売却額',
      '譲渡所得',
      '譲渡税',
      '手残り',
    };

    return keywords.any(text.contains);
  }

  bool _shouldResumeRealEstateCalculation(String text) {
    final normalized = text.replaceAll(RegExp(r'\s+'), '');

    const phrases = {
      '売却価格',
      '売却予定額',
      '売却額',
      'ローン残債',
      '土地取得価額',
      '土地取得費',
      '建物取得価額',
      '建物取得費',
      '購入時諸費用',
      '取得関連費用',
      '仲介手数料',
      '譲渡費用',
      '建物未償却残高',
      '減価償却累計額',
      '新築',
      '中古',
      '耐用年数',
      '建物構造',
      '取得日',
      '取得年月',
      '売却日',
      '保有期間',
      '長期譲渡',
      '短期譲渡',
      '利用区分',
      '所有者区分',
      '所有区分',
      '個人所有',
      '法人所有',
      '実効税率',
      '実行税率',
      '特別控除',
      '概算取得費',
      '同じ条件で',
      '前回と同じ',
      '先ほどと同じ',
      'その条件で',
      'この条件で',
      '再計算して',
    };

    return phrases.any(normalized.contains);
  }

  bool _isFinishCommand(String text) {
    final normalized = text.replaceAll(RegExp(r'\s+'), '');

    const keywords = [
      '計算終了',
      '計算を終了',
      '計算やめる',
      '計算はやめる',
      '計算しなくていい',
      '別の話',
      'もう大丈夫',
      'もういい',
    ];

    return keywords.any(normalized.contains);
  }

  String? _extractCaseNameChange(String text) {
    final normalized = text.trim();

    final pattern = RegExp(
      r'^(?:案件名|計算案件|計算メモ)(?:を|は)(.+?)(?:に|へ)(?:変更して|変更|して)$',
    );

    final match = pattern.firstMatch(normalized);

    if (match == null) {
      return null;
    }

    final newName = match.group(1)?.trim() ?? '';

    return newName.isEmpty ? null : newName;
  }

  String? _addCaseInfo(String? message) {
    if (message == null || message.isEmpty) {
      return message;
    }

    final caseName = _activeCaseName?.trim() ?? '';

    if (caseName.isEmpty) {
      return message;
    }

    return ['【案件情報】', '案件名：$caseName', '', message].join('\n');
  }

  void _clearCaseSelection() {
    _caseCandidates = [];
    _pendingCaseInput = null;
    _selectingCase = false;
  }

  void _finishCalculation({bool addUserMessage = false}) {
    setState(() {
      if (addUserMessage) {
        _messages.add('$_displayUserName: 計算終了');
      }

      _clearCaseSelection();
      _creatingNewCase = false;
      _lastFailedInput = null;
      _lastSuccessfulResultMessage = null;
      _calculationPending = false;
      _messages.add('$_conciergeName: 計算を終了しました。');
    });

    _controller.clear();
    _scrollToBottom();
  }

  void _retryLastRequest() {
    if (_lastFailedInput == null || _isLoading) return;
    _send();
  }

  Future<bool> _loadCaseCandidates(String userInput) async {
    final candidates = await _caseApi.getCandidates(
      caseType: 'real_estate_sale',
      userInput: userInput,
      limit: 5,
    );

    if (!mounted) return false;

    if (candidates.isEmpty) {
      _clearCaseSelection();
      return false;
    }

    final lines = <String>['以前の計算案件が見つかりました。', ''];

    for (var index = 0; index < candidates.length; index++) {
      final caseName = candidates[index]['case_name'] ?? '名称未設定';

      lines.add('${index + 1}. $caseName');
    }

    lines
      ..add('${candidates.length + 1}. 新しく追加')
      ..add('')
      ..add('利用する番号を入力してください。');

    setState(() {
      _caseCandidates = candidates;
      _pendingCaseInput = userInput;
      _selectingCase = true;
      _messages.add('$_conciergeName: ${lines.join('\n')}');
    });

    _scrollToBottom();
    return true;
  }

  Future<void> _handleCaseSelection(String inputText) async {
    final normalizedInput = inputText.replaceAllMapped(
      RegExp(r'[０-９]'),
      (match) => String.fromCharCode(match.group(0)!.codeUnitAt(0) - 0xFEE0),
    );
    final selectedNumber = int.tryParse(normalizedInput.trim());
    final newCaseNumber = _caseCandidates.length + 1;

    if (selectedNumber == null ||
        selectedNumber < 1 ||
        selectedNumber > newCaseNumber) {
      setState(() {
        _messages.add('$_displayUserName: $inputText');
        _messages.add('$_conciergeName: 1から$newCaseNumberまでの番号を入力してください。');
      });

      _controller.clear();
      _scrollToBottom();
      return;
    }

    final originalInput = _pendingCaseInput;

    if (originalInput == null || originalInput.isEmpty) {
      setState(() {
        _clearCaseSelection();
        _messages.add(
          '$_conciergeName: 計算条件を確認できませんでした。'
          'もう一度条件を入力してください。',
        );
      });

      _controller.clear();
      _scrollToBottom();
      return;
    }

    setState(() {
      _messages.add('$_displayUserName: $inputText');
      _isLoading = true;
    });

    _controller.clear();
    _scrollToBottom();

    try {
      if (selectedNumber == newCaseNumber) {
        _previousArguments.clear();

        final created = await _caseApi.createCase(
          caseType: 'real_estate_sale',
          propertyUsage: null,
          caseData: _previousArguments,
        );

        final createdCase = Map<String, dynamic>.from(
          created['case'] as Map? ?? {},
        );

        final caseId = strValue(created['case_id']);
        final caseName = strValue(createdCase['case_name'], fallback: 'その他売却');

        setState(() {
          _activeCaseId = caseId;
          _activeCaseName = caseName;
          _creatingNewCase = false;
          _calculationPending = true;
          _clearCaseSelection();
          _messages.add('$_conciergeName: 新しい計算案件「$caseName」を作成しました。');
        });

        await _executeCalculation(originalInput, addUserMessage: false);

        return;
      }
      final selectedCase = _caseCandidates[selectedNumber - 1];

      final caseId = strValue(selectedCase['case_id']);

      if (caseId.isEmpty) {
        throw Exception('選択した計算案件のIDを確認できませんでした');
      }

      final caseDetail = await _caseApi.getCase(caseId);
      final caseData = Map<String, dynamic>.from(
        caseDetail['case_data'] as Map? ?? {},
      );

      _previousArguments
        ..clear()
        ..addAll(caseData);

      final caseName = strValue(caseDetail['case_name'], fallback: '名称未設定');

      _activeCaseId = caseId;
      _activeCaseName = caseName;
      _creatingNewCase = false;

      setState(() {
        _clearCaseSelection();
        _calculationPending = true;
        _messages.add('$_conciergeName: 「$caseName」の条件を読み込みました。');
      });

      _scrollToBottom();

      await _executeCalculation(originalInput, addUserMessage: false);
    } catch (error) {
      debugPrint('計算案件選択エラー: $error');

      if (!mounted) return;

      setState(() {
        _messages.add(
          '$_conciergeName: 計算案件を読み込めませんでした。'
          '接続を確認して、もう一度お試しください。',
        );
      });

      _scrollToBottom();
    } finally {
      if (mounted) {
        setState(() {
          _isLoading = false;
        });
      }
    }
  }

  String? _buildCalculationReply(RealEstateResponse response) {
    final baseMessage = response.resultMessage;

    if (response.status != 'success' || response.result == null) {
      return baseMessage;
    }

    final result = response.result!;
    final buildingTaxBasisWarning =
        result['building_tax_basis_warning'] == true;

    if (!buildingTaxBasisWarning) {
      return baseMessage;
    }

    final theoreticalBuildingTaxBasis =
        (result['theoretical_building_tax_basis'] as num?)?.toInt();

    final buildingTaxBasisDifference =
        (result['building_tax_basis_difference'] as num?)?.toInt();

    final warningLines = <String>[
      '⚠️ 建物未償却残高の確認',
      '入力された建物未償却残高と、'
          '建物取得価額・構造・取得年月から算出した簿価に差異があります。',
    ];

    if (theoreticalBuildingTaxBasis != null) {
      warningLines.add(
        '・計算上の建物簿価：'
        '${_formatYen(theoreticalBuildingTaxBasis)}',
      );
    }

    if (buildingTaxBasisDifference != null) {
      warningLines.add(
        '・入力値との差額：'
        '${_formatYen(buildingTaxBasisDifference)}',
      );
    }

    warningLines.add('今回は入力された建物未償却残高を採用して計算しています。');

    return [
      if (baseMessage != null && baseMessage.isNotEmpty) baseMessage,
      '',
      ...warningLines,
    ].join('\n');
  }

  String _formatYen(int value) {
    final digits = value.abs().toString();
    final buffer = StringBuffer();

    for (var index = 0; index < digits.length; index++) {
      if (index > 0 && (digits.length - index) % 3 == 0) {
        buffer.write(',');
      }
      buffer.write(digits[index]);
    }

    final sign = value < 0 ? '-' : '';
    return '$sign${buffer.toString()}円';
  }

  Future<void> _sendNormalChat(String inputText) async {
    setState(() {
      _isLoading = true;
    });

    _controller.clear();
    _scrollToBottom();

    try {
      final response = await _normalChatApi.sendMessage(inputText);
      final reply = response['reply']?.toString().trim() ?? '';

      if (!mounted) return;

      setState(() {
        _messages.add(
          '$_conciergeName: ${reply.isEmpty ? '回答を取得できませんでした。' : reply}',
        );
      });

      _scrollToBottom();
    } catch (error) {
      debugPrint('通常会話エラー: $error');

      if (!mounted) return;

      setState(() {
        _messages.add(
          '$_conciergeName: 回答を取得できませんでした。'
          '接続を確認して、もう一度お試しください。',
        );
      });

      _scrollToBottom();
    } finally {
      if (mounted) {
        setState(() {
          _isLoading = false;
        });
      }
    }
  }

  Future<void> _executeCalculation(
    String inputText, {
    bool addUserMessage = true,
  }) async {
    if (addUserMessage) {
      setState(() {
        _messages.add('$_displayUserName: $inputText');
      });

      _scrollToBottom();
    }

    try {
      final response = await _api.calculateFromText(
        userInput: inputText,
        calculationPending: _calculationPending,
        previousArguments: _previousArguments,
      );

      _previousArguments
        ..clear()
        ..addAll(response.arguments);

      _lastFailedInput = null;

      if (response.status == 'success' && _creatingNewCase) {
        final propertyUsage =
            _previousArguments['property_usage']?.toString() ?? 'other';
        final created = await _caseApi.createCase(
          caseType: 'real_estate_sale',
          propertyUsage: propertyUsage,
          caseData: _previousArguments,
        );

        _activeCaseId = created['case_id']?.toString();
        final createdCase = Map<String, dynamic>.from(
          created['case'] as Map? ?? {},
        );
        _activeCaseName = strValue(createdCase['case_name'], fallback: '名称未設定');
        _creatingNewCase = false;
      } else if (_activeCaseId != null &&
          (response.status == 'missing_fields' ||
              response.status == 'success')) {
        String? updatedCaseName;

        final ownerType = _previousArguments['owner_type']?.toString();
        final propertyUsage = _previousArguments['property_usage']?.toString();

        final isDefaultCaseName =
            _activeCaseName == 'その他売却' ||
            _activeCaseName == '自宅売却' ||
            _activeCaseName == '投資用売却' ||
            _activeCaseName == '個人所有不動産売却' ||
            _activeCaseName == '法人所有不動産売却';

        if (isDefaultCaseName) {
          if (ownerType == 'corporate') {
            updatedCaseName = '法人所有不動産売却';
          } else if (ownerType == 'individual') {
            if (propertyUsage == 'owner_occupied') {
              updatedCaseName = '自宅売却';
            } else if (propertyUsage == 'investment') {
              updatedCaseName = '投資用売却';
            } else {
              updatedCaseName = '個人所有不動産売却';
            }
          } else if (propertyUsage == 'owner_occupied') {
            updatedCaseName = '自宅売却';
          } else if (propertyUsage == 'investment') {
            updatedCaseName = '投資用売却';
          }
        }

        if (updatedCaseName != null) {
          _activeCaseName = updatedCaseName;
        }

        await _caseApi.updateCase(
          caseId: _activeCaseId!,
          caseData: _previousArguments,
          caseName: updatedCaseName,
          propertyUsage: _previousArguments['property_usage']?.toString(),
        );
      }

      if (response.status == 'missing_fields') {
        _lastMissingFieldsMessage = response.followUpMessage;
      } else if (response.status == 'success') {
        _lastMissingFieldsMessage = null;
      }

      final responseMessage = response.status == 'missing_fields'
          ? response.followUpMessage
          : response.status == 'success'
          ? _buildCalculationReply(response)
          : '不動産売却計算の対象ではありません。';

      if (response.status == 'success') {
        _lastSuccessfulResultMessage = responseMessage;
      }

      final reply =
          response.status == 'missing_fields' || response.status == 'success'
          ? _addCaseInfo(responseMessage)
          : responseMessage;

      if (!mounted) return;

      setState(() {
        _messages.add('$_conciergeName: ${reply ?? '回答を取得できませんでした。'}');

        if (response.status == 'missing_fields' ||
            response.status == 'success' ||
            response.status == 'calculation_error' ||
            response.status == 'extraction_error') {
          _calculationPending = true;
        } else {
          _calculationPending = false;
          _previousArguments.clear();
        }
      });

      _scrollToBottom();
    } catch (error) {
      debugPrint('不動産計算APIエラー: $error');

      if (!mounted) return;

      setState(() {
        _lastFailedInput = inputText;
        _messages.add(
          '$_conciergeName: 通信できませんでした。'
          '接続を確認して、再試行してください。',
        );
      });

      _scrollToBottom();
    }
  }

  Future<void> _send() async {
    final text = _controller.text.trim();
    final retryText = text.isEmpty ? _lastFailedInput : null;
    final inputText = retryText ?? text;

    if (inputText.isEmpty || _isLoading) return;

    if ((_selectingCase || _calculationPending) &&
        _isFinishCommand(inputText)) {
      _finishCalculation(addUserMessage: true);
      return;
    }

    if (_selectingCase) {
      await _handleCaseSelection(inputText);
      return;
    }

    final newCaseName = _extractCaseNameChange(inputText);
    if (_calculationPending && newCaseName != null && _activeCaseId != null) {
      setState(() {
        _isLoading = true;
        _messages.add('$_displayUserName: $inputText');
      });

      _controller.clear();
      _scrollToBottom();

      try {
        await _caseApi.updateCase(
          caseId: _activeCaseId!,
          caseData: _previousArguments,
          caseName: newCaseName,
        );

        if (!mounted) return;

        setState(() {
          _activeCaseName = newCaseName;

          _messages.add('$_conciergeName: 案件名を「$newCaseName」に変更しました。');

          if (_lastSuccessfulResultMessage != null) {
            final resultMessage = _addCaseInfo(_lastSuccessfulResultMessage);

            if (resultMessage != null) {
              _messages.add('$_conciergeName: $resultMessage');
            }
          } else if (_lastMissingFieldsMessage != null) {
            final missingMessage = _addCaseInfo(_lastMissingFieldsMessage);

            if (missingMessage != null) {
              _messages.add('$_conciergeName: $missingMessage');
            }
          }
        });

        _scrollToBottom();
      } catch (error) {
        debugPrint('案件名変更エラー: $error');

        if (!mounted) return;

        setState(() {
          _messages.add(
            '$_conciergeName: 案件名を変更できませんでした。'
            '接続を確認して、もう一度お試しください。',
          );
        });

        _scrollToBottom();
      } finally {
        if (mounted) {
          setState(() {
            _isLoading = false;
          });
        }
      }

      return;
    }

    setState(() {
      _isLoading = true;

      if (retryText == null) {
        _messages.add('$_displayUserName: $inputText');
      }
    });

    _controller.clear();
    _scrollToBottom();

    try {
      if (!_calculationPending &&
          _activeCaseId != null &&
          _previousArguments.isNotEmpty &&
          _shouldResumeRealEstateCalculation(inputText)) {
        _calculationPending = true;

        await _executeCalculation(inputText, addUserMessage: false);

        return;
      }
      if (!_calculationPending &&
          _previousArguments.isEmpty &&
          retryText == null &&
          (_containsRealEstateSaleHint(inputText) ||
              _shouldResumeRealEstateCalculation(inputText))) {
        final selectionRequired = await _loadCaseCandidates(inputText);

        if (selectionRequired) {
          return;
        }
      }

      if (_calculationPending &&
          _shouldResumeRealEstateCalculation(inputText)) {
        await _executeCalculation(inputText, addUserMessage: false);
      } else {
        if (_calculationPending) {
          _calculationPending = false;
        }

        await _sendNormalChat(inputText);
      }
    } catch (error) {
      debugPrint('不動産計算開始エラー: $error');

      if (!mounted) return;

      setState(() {
        _lastFailedInput = inputText;
        _messages.add(
          '$_conciergeName: 通信できませんでした。'
          '接続を確認して、再試行してください。',
        );
      });

      _scrollToBottom();
    } finally {
      if (mounted) {
        setState(() {
          _isLoading = false;
        });
      }
    }
  }

  static String strValue(Object? value, {String fallback = ''}) {
    final text = value?.toString().trim() ?? '';
    return text.isEmpty ? fallback : text;
  }

  @override
  void dispose() {
    _controller.dispose();
    _scrollController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('不動産売却計算')),
      body: Container(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: _colorTheme.backgroundColors,
          ),
        ),
        child: Column(
          children: [
            if (_selectingCase || _calculationPending)
              Container(
                width: double.infinity,
                padding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 10,
                ),
                color: Theme.of(context).colorScheme.primaryContainer,
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        _selectingCase
                            ? '不動産売却計算モードです。利用する案件を選択してください。'
                            : '不動産売却計算を継続中です。条件の追加・変更ができます。',
                      ),
                    ),
                    const SizedBox(width: 8),
                    TextButton(
                      onPressed: _isLoading ? null : () => _finishCalculation(),
                      child: const Text('計算終了'),
                    ),
                  ],
                ),
              ),
            Expanded(
              child: ListView.builder(
                controller: _scrollController,
                reverse: true,
                padding: const EdgeInsets.all(16),
                itemCount: _messages.length,
                itemBuilder: (_, index) {
                  final messageIndex = _messages.length - 1 - index;

                  return Padding(
                    padding: const EdgeInsets.only(bottom: 12),
                    child: Text(
                      _messages[messageIndex],
                      style: TextStyle(color: _colorTheme.textColor),
                    ),
                  );
                },
              ),
            ),
            if (_lastFailedInput != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    onPressed: _isLoading ? null : _retryLastRequest,
                    icon: const Icon(Icons.refresh),
                    label: const Text('再試行'),
                  ),
                ),
              ),
            Padding(
              padding: const EdgeInsets.all(16),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _controller,
                      minLines: 1,
                      maxLines: 4,
                      enabled: !_isLoading,
                      onSubmitted: (_) => _send(),
                      decoration: InputDecoration(
                        hintText: _selectingCase
                            ? '利用する案件の番号を入力'
                            : _calculationPending
                            ? '条件の追加・変更、または「計算終了」と入力'
                            : '不動産売却の条件を入力',
                        border: OutlineInputBorder(
                          borderSide: BorderSide(
                            color: _colorTheme.borderColor,
                          ),
                        ),
                        enabledBorder: OutlineInputBorder(
                          borderSide: BorderSide(
                            color: _colorTheme.borderColor,
                          ),
                        ),
                        focusedBorder: OutlineInputBorder(
                          borderSide: BorderSide(
                            color: _colorTheme.borderColor,
                            width: 2,
                          ),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  IconButton(
                    color: _colorTheme.borderColor,
                    onPressed: _isLoading ? null : _send,
                    icon: _isLoading
                        ? const SizedBox(
                            width: 24,
                            height: 24,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.send),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
