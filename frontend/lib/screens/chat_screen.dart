import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';
import 'package:uuid/uuid.dart';

import '../config/app_config.dart';
import '../models/real_estate_response.dart';
import '../services/calculation_case_api_service.dart';
import '../services/real_estate_api_service.dart';
import '../services/user_settings_api_service.dart';
import '../theme/app_color_theme.dart';
import '../services/normal_chat_api_service.dart';
import '../services/point_api_service.dart';
import '../services/saved_chat_api_service.dart';

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, this.onMenuPressed});

  final VoidCallback? onMenuPressed;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}
//================================================

// 会話ターンの区切りに使用する横方向の点線
class _DashedDivider extends StatelessWidget {
  const _DashedDivider({
    this.color,
    this.dashWidth = 6,
    this.dashGap = 4,
    this.thickness = 1,
  });

  final Color? color;
  final double dashWidth;
  final double dashGap;
  final double thickness;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: double.infinity,
      height: thickness,
      child: CustomPaint(
        painter: _DashedDividerPainter(
          color: color ?? Theme.of(context).dividerColor,
          dashWidth: dashWidth,
          dashGap: dashGap,
          thickness: thickness,
        ),
      ),
    );
  }
}
//================================================

// 横方向の点線を描画する
class _DashedDividerPainter extends CustomPainter {
  const _DashedDividerPainter({
    required this.color,
    required this.dashWidth,
    required this.dashGap,
    required this.thickness,
  });

  final Color color;
  final double dashWidth;
  final double dashGap;
  final double thickness;

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = color
      ..strokeWidth = thickness
      ..strokeCap = StrokeCap.square;

    var startX = 0.0;

    while (startX < size.width) {
      final endX = (startX + dashWidth).clamp(0.0, size.width);

      canvas.drawLine(Offset(startX, 0), Offset(endX, 0), paint);

      startX += dashWidth + dashGap;
    }
  }

  @override
  bool shouldRepaint(covariant _DashedDividerPainter oldDelegate) {
    return oldDelegate.color != color ||
        oldDelegate.dashWidth != dashWidth ||
        oldDelegate.dashGap != dashGap ||
        oldDelegate.thickness != thickness;
  }
}
//================================================

class _ChatScreenState extends State<ChatScreen> {
  final _controller = TextEditingController();
  final _scrollController = ScrollController();

  bool _isInitialScrollPending = false;

  final _messages = <String>[];
  final _historyMessages = <Map<String, dynamic>>[];
  // 通常会話の履歴未反映分をmessage_idごとに管理する
  final _pendingNormalChatMessages = <String, List<String>>{};
  final _previousArguments = <String, dynamic>{};
  final _api = RealEstateApiService(baseUrl: AppConfig.apiBaseUrl);
  final _caseApi = CalculationCaseApiService(baseUrl: AppConfig.apiBaseUrl);
  final _settingsApi = UserSettingsApiService(baseUrl: AppConfig.apiBaseUrl);
  final _normalChatApi = NormalChatApiService(baseUrl: AppConfig.apiBaseUrl);
  final _pointApi = PointApiService(baseUrl: AppConfig.apiBaseUrl);
  final _savedChatApi = SavedChatApiService(baseUrl: AppConfig.apiBaseUrl);

  bool _isDetailLoading = false;
  String? _savingChatMessageId;
  Set<String> _savedChatMessageIds = {};

  Map<String, dynamic> _pointBalance = {};
  String? _purchasingProductCode;
  int _purchaseOperationSequence = 0;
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
  String? _normalChatRequestId;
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
    _loadInitialData();
  }

  // 最下部が伸びなくなるまでフレーム単位で追従する
  void _scheduleInitialScroll() {
    if (!_isInitialScrollPending) return;

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          !_isInitialScrollPending ||
          !_scrollController.hasClients) {
        return;
      }

      final currentMaxExtent = _scrollController.position.maxScrollExtent;

      _scrollController.jumpTo(currentMaxExtent);

      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted ||
            !_isInitialScrollPending ||
            !_scrollController.hasClients) {
          return;
        }

        final updatedMaxExtent = _scrollController.position.maxScrollExtent;

        if ((updatedMaxExtent - currentMaxExtent).abs() > 0.5) {
          _scheduleInitialScroll();
          return;
        }

        _scrollController.jumpTo(updatedMaxExtent);
        _isInitialScrollPending = false;
      });
    });
  }
  //================================================

  // 認証セッションの復元を待って初期データを取得する
  Future<void> _loadInitialData() async {
    const maxAttempts = 20;
    const retryInterval = Duration(milliseconds: 100);

    for (var attempt = 0; attempt < maxAttempts; attempt++) {
      final session = Supabase.instance.client.auth.currentSession;
      final accessToken = session?.accessToken ?? '';

      if (accessToken.isNotEmpty) {
        await Future.wait([
          _loadUserSettings(),
          _loadPointBalance(),
          _loadNormalChatMessages(),
          _loadSavedChatMessageIds(),
        ]);

        if (!mounted) return;

        _isInitialScrollPending = true;
        _scheduleInitialScroll();

        return;
      }

      await Future<void>.delayed(retryInterval);

      if (!mounted) return;
    }

    debugPrint(
      '初期データ取得エラー: '
      '認証セッションを確認できませんでした',
    );
  }
  //================================================

  // ログイン中ユーザーの設定を取得する
  Future<void> _loadUserSettings({bool canRetry = true}) async {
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

      if (!canRetry || !mounted) return;

      await Future<void>.delayed(const Duration(seconds: 1));

      if (!mounted) return;

      await _loadUserSettings(canRetry: false);
    }
  }
  //================================================

  // 通常会話ルームの履歴を取得し、一時表示との重複を解消する
  Future<bool> _loadNormalChatMessages() async {
    try {
      final messages = await _normalChatApi.getMessages();
      if (!mounted) return false;

      final savedMessageIds = messages
          .map((message) => message['message_id']?.toString() ?? '')
          .where((id) => id.isNotEmpty)
          .toSet();

      setState(() {
        _historyMessages
          ..clear()
          ..addAll(messages);

        // DBに質問と回答が揃った会話だけ一時表示を削除する
        final completedIds = <String>[];

        for (final entry in _pendingNormalChatMessages.entries) {
          if (!savedMessageIds.contains(entry.key)) continue;

          final matching = messages.where(
            (message) => message['message_id']?.toString() == entry.key,
          );

          final hasUser = matching.any(
            (message) => message['role'] == 'user',
          );

          final hasAssistant = matching.any(
            (message) => message['role'] == 'assistant',
          );

          if (!hasUser || !hasAssistant) continue;

          for (final text in entry.value) {
            _messages.remove(text);
          }

          completedIds.add(entry.key);
        }

        for (final id in completedIds) {
          _pendingNormalChatMessages.remove(id);
        }
      });

      return true;
    } catch (error) {
      debugPrint('会話履歴取得エラー: $error');
      return false;
    }
  }
  //================================================

  // 保存済み会話の元メッセージIDを取得する
  Future<void> _loadSavedChatMessageIds() async {
    try {
      final savedChats = await _savedChatApi.getSavedChats();

      if (!mounted) {
        return;
      }

      setState(() {
        _savedChatMessageIds = savedChats
            .map((chat) => chat['original_message_id']?.toString().trim() ?? '')
            .where((messageId) => messageId.isNotEmpty)
            .toSet();
      });
    } catch (error) {
      debugPrint('保存済み会話ID取得エラー: $error');
    }
  }
  //================================================

  // 同じmessage_idのユーザー質問とAI回答を会話ターンへまとめる
  List<Map<String, dynamic>> get _normalChatTurns {
    final groupedMessages = <String, List<Map<String, dynamic>>>{};
    final messageIdOrder = <String>[];

    for (final message in _historyMessages) {
      final messageId = message['message_id']?.toString().trim() ?? '';

      if (messageId.isEmpty) continue;

      if (!groupedMessages.containsKey(messageId)) {
        groupedMessages[messageId] = [];
        messageIdOrder.add(messageId);
      }

      groupedMessages[messageId]!.add(message);
    }

    final completedDetailParentIds = _historyMessages
        .where((message) {
          final role = message['role']?.toString() ?? '';
          final processingType = message['processing_type']?.toString() ?? '';
          final parentMessageId =
              message['parent_message_id']?.toString().trim() ?? '';

          return role == 'assistant' &&
              {
                'detailed_search',
                'detailed_analysis',
                'detailed_search_analysis',
              }.contains(processingType) &&
              parentMessageId.isNotEmpty;
        })
        .map((message) => message['parent_message_id'].toString().trim())
        .toSet();

    final turns = <Map<String, dynamic>>[];

    for (final messageId in messageIdOrder) {
      final messages = groupedMessages[messageId]!;
      Map<String, dynamic>? userMessage;
      Map<String, dynamic>? assistantMessage;

      for (final message in messages) {
        final role = message['role']?.toString() ?? '';

        if (role == 'user') {
          userMessage = message;
        } else if (role == 'assistant') {
          assistantMessage = message;
        }
      }

      if (userMessage == null && assistantMessage == null) continue;

      final sourceMessage = assistantMessage ?? userMessage!;
      final processingType = sourceMessage['processing_type']?.toString() ?? '';
      final responseMode = sourceMessage['response_mode']?.toString() ?? '';
      final parentMessageId =
          sourceMessage['parent_message_id']?.toString().trim() ?? '';
      final generalCalculationResult =
          sourceMessage['general_calculation_result'];

      turns.add({
        'message_id': messageId,
        'user_content': userMessage?['content']?.toString() ?? '',
        'assistant_content': assistantMessage?['content']?.toString() ?? '',
        'processing_type': processingType,
        'response_mode': responseMode,
        'parent_message_id': parentMessageId,
        'requires_estimation': sourceMessage['requires_estimation'] == true,
        'general_calculation_result': generalCalculationResult is Map
            ? Map<String, dynamic>.from(generalCalculationResult)
            : null,
        'detail_completed': completedDetailParentIds.contains(messageId),
        'created_at': sourceMessage['created_at']?.toString() ?? '',
      });
    }

    return turns;
  }
  //================================================

  // 会話入力が詳細回答の依頼か判定する
  bool _isDetailRequestMessage(String inputText) {
    final text = inputText.replaceAll(RegExp(r'\s+'), '').trim();
    const detailPhrases = [
      '詳細を教えて',
      '詳しく教えて',
      '詳細出して',
      '詳細を出して',
      '詳しく出して',
      '詳しく分析して',
      '詳細に分析して',
      'もっと詳しく',
      '詳細回答を作って',
      '詳しい回答を作って',
      '詳細を表示して',
      '詳細に表示して',
      '詳しく表示して',
      '詳細表示して',
      '詳細回答を表示して',
      '詳しい回答を表示して',
    ];
    return detailPhrases.any(text.contains);
  }
  //================================================

  // 簡易処理種別に対応する詳細処理種別を返す
  String? _getDetailType(String processingType) {
    return switch (processingType) {
      'simple_search' => 'detailed_search',
      'simple_analysis' => 'detailed_analysis',
      'real_estate_calculation' => 'detailed_analysis',
      'simple_search_analysis' => 'detailed_search_analysis',
      _ => null,
    };
  }
  //================================================

  // 簡易処理種別に対応する詳細ボタン名を返す
  String? _getDetailButtonLabel(String processingType) {
    return switch (processingType) {
      'simple_search' => '🔎 詳しく調べる（5pt）',
      'simple_analysis' => '📊 詳しく分析する（5pt）',
      'real_estate_calculation' => '📊 計算結果を詳しく見る（5pt）',
      'simple_search_analysis' => '🔎📊 詳しく調べて分析する（10pt）',
      _ => null,
    };
  }
  //================================================

  // 回答モードの表示名を返す
  // String _getResponseModeLabel(String responseMode) {
  //   return switch (responseMode) {
  //     'micro_chat' => '挨拶',
  //     'analysis' => '分析',
  //     'conversation' => '会話',
  //     'support' => '相談',
  //     'factual' => '質問',
  //     'short_chat' => '雑談',
  //     'default' => 'その他',
  //     _ => '不明',
  //   };
  // }
  //================================================

  // DB履歴から1つの会話ターンを表示する
  Widget _buildNormalChatTurn(Map<String, dynamic> turn) {
    final messageId = turn['message_id']?.toString() ?? '';
    final userContent = turn['user_content']?.toString().trim() ?? '';
    final assistantContent = turn['assistant_content']?.toString().trim() ?? '';
    final processingType = turn['processing_type']?.toString() ?? '';
    // 回答モード指定機能を再検討するまで表示では使用しない
    // final responseMode = turn['response_mode']?.toString() ?? '';
    final parentMessageId = turn['parent_message_id']?.toString().trim() ?? '';
    final detailCompleted = turn['detail_completed'] == true;
    final detailType = _getDetailType(processingType);
    final detailButtonLabel = _getDetailButtonLabel(processingType);
    final generalCalculationResult = turn['general_calculation_result'];
    final isRealEstateSuccess =
        processingType != 'real_estate_calculation' ||
        generalCalculationResult is Map &&
            generalCalculationResult['status'] == 'success' &&
            generalCalculationResult['calculation_type'] == 'real_estate_sale';

    final canRequestDetail =
        messageId.isNotEmpty &&
        userContent.isNotEmpty &&
        assistantContent.isNotEmpty &&
        parentMessageId.isEmpty &&
        !detailCompleted &&
        detailType != null &&
        detailButtonLabel != null &&
        isRealEstateSuccess;

    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (userContent.isNotEmpty) ...[
            Text(
              _displayUserName,
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 4),
            Text(userContent, style: TextStyle(color: _colorTheme.textColor)),
            const SizedBox(height: 12),
          ],
          if (assistantContent.isNotEmpty) ...[
            Text(
              _conciergeName,
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 4),
            Text(
              assistantContent,
              style: TextStyle(color: _colorTheme.textColor),
            ),
          ],
          if (detailCompleted) ...[
            const SizedBox(height: 12),
            const Text(
              '✅ 詳細回答を作成済みです',
              style: TextStyle(fontWeight: FontWeight.bold),
            ),
          ] else if (canRequestDetail) ...[
            const SizedBox(height: 12),
            OutlinedButton(
              onPressed: _isDetailLoading
                  ? null
                  : () => _showDetailConfirmationDialog(
                      originalMessageId: messageId,
                      detailType: detailType,
                    ),
              child: Text(detailButtonLabel),
            ),
          ],
          const SizedBox(height: 8),
          Align(
            alignment: Alignment.centerRight,
            child: IconButton(
              onPressed:
                  userContent.isEmpty ||
                      assistantContent.isEmpty ||
                      _savingChatMessageId != null
                  ? null
                  : () => _saveChat(messageId),
              icon: _savingChatMessageId == messageId
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : Icon(
                      _savedChatMessageIds.contains(messageId)
                          ? Icons.star
                          : Icons.star_border,
                    ),
              tooltip: '会話保存',
              visualDensity: VisualDensity.compact,
            ),
          ),
          const SizedBox(height: 4),
          _DashedDivider(
            color: _colorTheme.textColor.withValues(alpha: 0.35),
            dashWidth: 7,
            dashGap: 5,
            thickness: 1.2,
          ),
          const SizedBox(height: 12),
        ],
      ),
    );
  }
  //================================================

  // ログイン中ユーザーのポイント残高を取得する
  Future<void> _loadPointBalance({bool canRetry = true}) async {
    try {
      final balance = await _pointApi.getBalance();

      if (!mounted) return;

      setState(() {
        _pointBalance = balance;
      });
    } catch (error) {
      debugPrint('ポイント残高取得エラー: $error');

      if (!canRetry || !mounted) return;

      await Future<void>.delayed(const Duration(seconds: 1));

      if (!mounted) return;

      await _loadPointBalance(canRetry: false);
    }
  }
  //================================================

  // 数値を3桁区切りで表示する
  String _formatPointNumber(int value) {
    final digits = value.abs().toString();
    final buffer = StringBuffer();

    for (var index = 0; index < digits.length; index++) {
      if (index > 0 && (digits.length - index) % 3 == 0) {
        buffer.write(',');
      }
      buffer.write(digits[index]);
    }

    return '${value < 0 ? '-' : ''}${buffer.toString()}';
  }
  //================================================

  // ポイント履歴の日時を日本時間形式で表示する
  String _formatPointDate(Object? value) {
    final text = value?.toString().trim() ?? '';
    final dateTime = DateTime.tryParse(text);

    if (dateTime == null) return text;

    final localDateTime = dateTime.toLocal();
    final month = localDateTime.month.toString().padLeft(2, '0');
    final day = localDateTime.day.toString().padLeft(2, '0');
    final hour = localDateTime.hour.toString().padLeft(2, '0');
    final minute = localDateTime.minute.toString().padLeft(2, '0');

    return '${localDateTime.year}/$month/$day $hour:$minute';
  }
  //================================================

  // ポイント商品購入用の重複しない操作IDを生成する
  String _createPurchaseOperationId(String productCode) {
    _purchaseOperationSequence++;

    return [
      'point_purchase',
      productCode,
      DateTime.now().microsecondsSinceEpoch,
      _purchaseOperationSequence,
    ].join('_');
  }
  //================================================

  // 選択したポイント商品を購入する
  Future<void> _purchasePointProduct(
    Map<String, dynamic> product,
    BuildContext dialogContext,
  ) async {
    final productCode = product['product_code']?.toString() ?? '';
    final productName = product['product_name']?.toString() ?? '';

    if (productCode.isEmpty || _purchasingProductCode != null) return;

    setState(() {
      _purchasingProductCode = productCode;
    });

    try {
      final result = await _pointApi.purchasePointProduct(
        productCode: productCode,
        operationId: _createPurchaseOperationId(productCode),
      );
      final resultStatus = result['result_status']?.toString() ?? 'error';

      if (!mounted || !dialogContext.mounted) return;

      if (resultStatus == 'purchased') {
        Navigator.of(dialogContext).pop();

        await _loadPointBalance();

        if (!mounted) return;

        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text('$productNameを購入しました。')));
        return;
      }

      final message = switch (resultStatus) {
        'insufficient_points' => 'ポイントが不足しています。',
        'already_processed' => 'この購入処理はすでに完了しています。',
        'product_disabled' => '現在、この商品は購入できません。',
        'product_not_found' => '購入商品を確認できませんでした。',
        _ => 'ポイント商品を購入できませんでした。',
      };

      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      debugPrint('ポイント商品購入エラー: $error');

      if (!mounted) return;

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('ポイント商品を購入できませんでした。')));
    } finally {
      if (mounted) {
        setState(() {
          _purchasingProductCode = null;
        });
      }
    }
  }
  //================================================

  // ポイント残高と履歴を表示する
  Future<void> _showPointDetailDialog() async {
    try {
      final results = await Future.wait([
        _pointApi.getTransactions(),
        _pointApi.getActiveEntitlements(),
        _pointApi.getActiveEntitlementGrants(),
        _pointApi.getPointProducts(),
        _pointApi.getRewardAdEligibility(placementCode: 'point_detail_reward'),
      ]);
      final transactions = results[0] as List<Map<String, dynamic>>;
      final entitlements = results[1] as List<Map<String, dynamic>>;
      final entitlementGrants = results[2] as List<Map<String, dynamic>>;
      final products = results[3] as List<Map<String, dynamic>>;
      final rewardAdStatus = results[4] as Map<String, dynamic>;

      final rewardAdResultStatus =
          rewardAdStatus['result_status']?.toString() ?? 'error';
      final placementRewardedCount =
          (rewardAdStatus['placement_rewarded_count'] as num?)?.toInt() ?? 0;
      final totalRewardedCount =
          (rewardAdStatus['total_rewarded_count'] as num?)?.toInt() ?? 0;
      final placementDailyLimit =
          (rewardAdStatus['placement_daily_limit'] as num?)?.toInt() ?? 10;
      final totalDailyLimit =
          (rewardAdStatus['total_daily_limit'] as num?)?.toInt() ?? 20;
      final cooldownRemainingSeconds =
          (rewardAdStatus['cooldown_remaining_seconds'] as num?)?.toInt() ?? 0;

      if (!mounted) return;

      const transactionLabels = {
        'earn': '獲得',
        'use': '使用',
        'expire': '失効',
        'adjust': '調整',
      };
      const reasonLabels = {
        'initial_registration': '初回登録',
        'rewarded_ad': '動画広告視聴',
        'point_product_purchase': 'ポイント商品購入',
        'point_expiration': '有効期限切れ',
        'admin_adjustment': '運営による調整',
        'initial_test_reward': 'テストポイント付与',
      };
      const entitlementLabels = {
        'premium_personality': '有料人格パス',
        'ad_free': '広告OFF',
      };
      const grantLabels = {
        'saved_chat_plus': '会話保存枠追加',
        'daily_chat_plus': '1日の会話上限追加',
      };

      await showDialog<void>(
        context: context,
        builder: (dialogContext) {
          return AlertDialog(
            title: const Text('ポイント詳細'),
            content: SizedBox(
              width: 480,
              child: SingleChildScrollView(
                child: Padding(
                  padding: const EdgeInsets.only(right: 16),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '保有ポイント：'
                        '${_formatPointNumber((_pointBalance['available_points'] as num?)?.toInt() ?? 0)}pt',
                        style: const TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 12),
                      Wrap(
                        spacing: 24,
                        runSpacing: 8,
                        children: [
                          Text(
                            '累計獲得：'
                            '${_formatPointNumber((_pointBalance['lifetime_earned_points'] as num?)?.toInt() ?? 0)}pt',
                          ),
                          Text(
                            '累計使用：'
                            '${_formatPointNumber((_pointBalance['lifetime_used_points'] as num?)?.toInt() ?? 0)}pt',
                          ),
                          Text(
                            '累計失効：'
                            '${_formatPointNumber((_pointBalance['lifetime_expired_points'] as num?)?.toInt() ?? 0)}pt',
                          ),
                        ],
                      ),
                      const Divider(height: 32),
                      const Text(
                        'ポイントショップ',
                        style: TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 8),
                      if (products.isEmpty)
                        const Text('現在購入できるポイント商品はありません。')
                      else
                        ...products.map((product) {
                          final productName =
                              product['product_name']?.toString() ?? '';
                          final productDescription =
                              product['product_description']
                                  ?.toString()
                                  .trim() ??
                              '';
                          final pointCost =
                              (product['point_cost'] as num?)?.toInt() ?? 0;
                          final availablePoints =
                              (_pointBalance['available_points'] as num?)
                                  ?.toInt() ??
                              0;
                          final canPurchase =
                              availablePoints >= pointCost &&
                              _purchasingProductCode == null;

                          return Padding(
                            padding: const EdgeInsets.only(bottom: 12),
                            child: Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        productName,
                                        style: const TextStyle(
                                          fontWeight: FontWeight.bold,
                                        ),
                                      ),
                                      if (productDescription.isNotEmpty)
                                        Text(productDescription),
                                      if (availablePoints < pointCost)
                                        Text(
                                          'あと${_formatPointNumber(pointCost - availablePoints)}pt必要です。',
                                        ),
                                    ],
                                  ),
                                ),
                                const SizedBox(width: 12),
                                OutlinedButton(
                                  onPressed: canPurchase
                                      ? () => _purchasePointProduct(
                                          product,
                                          dialogContext,
                                        )
                                      : null,
                                  child: Text(
                                    '${_formatPointNumber(pointCost)}ptで購入',
                                  ),
                                ),
                              ],
                            ),
                          );
                        }),

                      const Divider(height: 32),
                      const Text(
                        'ポイントを獲得',
                        style: TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 8),
                      const Text('動画広告を最後まで視聴するとポイントを獲得できます。'),
                      const SizedBox(height: 4),
                      Text(
                        'この画面での本日の視聴：'
                        '$placementRewardedCount / $placementDailyLimit回'
                        '｜全体：$totalRewardedCount / $totalDailyLimit回',
                      ),
                      if (rewardAdResultStatus == 'cooldown_active')
                        Text(
                          '次回視聴まで：'
                          '${(cooldownRemainingSeconds ~/ 60).toString().padLeft(2, '0')}:'
                          '${(cooldownRemainingSeconds % 60).toString().padLeft(2, '0')}',
                        )
                      else if (rewardAdResultStatus ==
                          'placement_daily_limit_reached')
                        const Text('この画面からの本日の視聴上限に達しています。')
                      else if (rewardAdResultStatus ==
                          'total_daily_limit_reached')
                        const Text('本日の動画広告の視聴上限に達しています。')
                      else if (rewardAdResultStatus == 'error')
                        const Text('広告の視聴状況を確認できませんでした。'),
                      const SizedBox(height: 8),
                      const OutlinedButton(
                        onPressed: null,
                        child: Text('動画を視聴してポイント獲得'),
                      ),
                      const SizedBox(height: 4),
                      const Text('現在は広告機能の準備中です。'),

                      if (entitlements.isNotEmpty ||
                          entitlementGrants.isNotEmpty) ...[
                        const Divider(height: 32),
                        const Text(
                          '利用中の機能',
                          style: TextStyle(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 8),
                        ...entitlements.map((entitlement) {
                          final entitlementCode =
                              entitlement['entitlement_code']?.toString() ?? '';
                          final entitlementLabel =
                              entitlementLabels[entitlementCode] ??
                              entitlementCode;
                          final expiresAt = _formatPointDate(
                            entitlement['expires_at'],
                          );

                          final entitlementDetail = switch (entitlementCode) {
                            'ad_free' => '通常広告を非表示',
                            'premium_personality' => 'すべての💎付き人格を利用可能',
                            _ => '',
                          };

                          return Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  entitlementLabel,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                                Text(
                                  [
                                    if (entitlementDetail.isNotEmpty)
                                      entitlementDetail,
                                    if (expiresAt.isNotEmpty) '有効期限：$expiresAt',
                                  ].join('｜'),
                                ),
                              ],
                            ),
                          );
                        }),
                        ...entitlementGrants.map((grant) {
                          final entitlementCode =
                              grant['entitlement_code']?.toString() ?? '';
                          final entitlementLabel =
                              grantLabels[entitlementCode] ?? entitlementCode;
                          final quantity =
                              (grant['quantity'] as num?)?.toInt() ?? 0;
                          final expiresAt = _formatPointDate(
                            grant['expires_at'],
                          );

                          final entitlementDetail = switch (entitlementCode) {
                            'saved_chat_plus' => '保存上限＋$quantity件',
                            'daily_chat_plus' => '1日の会話上限＋$quantity回',
                            _ => '追加数量：$quantity',
                          };

                          return Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  entitlementLabel,
                                  style: const TextStyle(
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                                Text(
                                  [
                                    entitlementDetail,
                                    if (expiresAt.isNotEmpty) '有効期限：$expiresAt',
                                  ].join('｜'),
                                ),
                              ],
                            ),
                          );
                        }),
                      ],
                      const Divider(height: 32),
                      const Text(
                        'ポイント履歴',
                        style: TextStyle(fontWeight: FontWeight.bold),
                      ),
                      const SizedBox(height: 8),
                      if (transactions.isEmpty)
                        const Text('まだポイント履歴はありません。')
                      else
                        SizedBox(
                          height: 320,
                          child: ListView.separated(
                            itemCount: transactions.length,
                            separatorBuilder: (_, _) => const Divider(),
                            itemBuilder: (_, index) {
                              final transaction = transactions[index];
                              final transactionType =
                                  transaction['transaction_type']?.toString() ??
                                  '';
                              final points =
                                  (transaction['points'] as num?)?.toInt() ?? 0;
                              final balanceAfter =
                                  (transaction['balance_after'] as num?)
                                      ?.toInt() ??
                                  0;
                              final reasonCode =
                                  transaction['reason_code']?.toString() ?? '';
                              final description =
                                  transaction['description']
                                      ?.toString()
                                      .trim() ??
                                  '';
                              final typeLabel =
                                  transactionLabels[transactionType] ??
                                  transactionType;
                              final reasonLabel =
                                  reasonLabels[reasonCode] ??
                                  (description.isNotEmpty
                                      ? description
                                      : reasonCode);
                              final pointText = points > 0
                                  ? '+${_formatPointNumber(points)}pt'
                                  : '${_formatPointNumber(points)}pt';

                              return ListTile(
                                contentPadding: EdgeInsets.zero,
                                title: Text(
                                  '${_formatPointDate(transaction['created_at'])}｜'
                                  '$typeLabel $pointText',
                                  style: const TextStyle(
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                                subtitle: Text(
                                  reasonLabel.isEmpty
                                      ? '処理後残高：'
                                            '${_formatPointNumber(balanceAfter)}pt'
                                      : '$reasonLabel｜処理後残高：'
                                            '${_formatPointNumber(balanceAfter)}pt',
                                ),
                              );
                            },
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(dialogContext).pop(),
                child: const Text('閉じる'),
              ),
            ],
          );
        },
      );
    } catch (error) {
      debugPrint('ポイント詳細取得エラー: $error');

      if (!mounted) return;

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('ポイント詳細を取得できませんでした。')));
    }
  }
  //================================================

  Future<void> _scrollToBottom() async {
    await Future<void>.delayed(const Duration(milliseconds: 100));

    if (!mounted || !_scrollController.hasClients) return;

    await _scrollController.animateTo(
      _scrollController.position.maxScrollExtent,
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

  // 不動産売却計算を終了して状態と表示を更新する
  Future<void> _finishCalculation({String userContent = '計算終了'}) async {
    const assistantContent = '計算を終了しました。';

    try {
      await _api.saveConversationTurn(
        userContent: userContent,
        assistantContent: assistantContent,
      );
    } catch (error) {
      debugPrint('計算終了履歴保存エラー: $error');
    }

    if (!mounted) return;

    setState(() {
      _clearCaseSelection();
      _creatingNewCase = false;
      _activeCaseId = null;
      _activeCaseName = null;
      _previousArguments.clear();
      _lastFailedInput = null;
      _lastSuccessfulResultMessage = null;
      _lastMissingFieldsMessage = null;
      _calculationPending = false;
      _messages.clear();
    });

    _controller.clear();
    await _loadNormalChatMessages();

    if (!mounted) return;

    _scrollToBottom();
  }

  void _retryLastRequest() {
    if (_lastFailedInput == null || _isLoading) return;
    _send();
  }
  //================================================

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

    final assistantContent = lines.join('\n');

    await _api.saveConversationTurn(
      userContent: userInput,
      assistantContent: assistantContent,
    );

    if (!mounted) return false;

    setState(() {
      _caseCandidates = candidates;
      _pendingCaseInput = userInput;
      _selectingCase = true;
      _messages.clear();
    });

    await _loadNormalChatMessages();

    if (!mounted) return false;

    _scrollToBottom();
    return true;
  }
  //================================================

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

        final assistantContent = '新しい計算案件「$caseName」を作成しました。';

        setState(() {
          _activeCaseId = caseId;
          _activeCaseName = caseName;
          _creatingNewCase = false;
          _calculationPending = true;
          _clearCaseSelection();
          _messages.clear();
        });

        await _executeCalculation(
          originalInput,
          addUserMessage: false,
          leadingAssistantContent: assistantContent,
          historyUserContent: inputText,
        );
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

      final assistantContent = '「$caseName」の条件を読み込みました。';

      setState(() {
        _clearCaseSelection();
        _calculationPending = true;
        _messages.clear();
      });

      await _executeCalculation(
        originalInput,
        addUserMessage: false,
        leadingAssistantContent: assistantContent,
        historyUserContent: inputText,
      );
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
  //================================================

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
  //================================================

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
  //================================================

  // 詳細処理種別に対応する必要ポイントを返す
  int _getDetailPointCost(String detailType) {
    return switch (detailType) {
      'detailed_search' => 5,
      'detailed_analysis' => 5,
      'detailed_search_analysis' => 10,
      _ => 0,
    };
  }
  //================================================

  // 詳細回答の作成確認ダイアログを表示する
  Future<void> _showDetailConfirmationDialog({
    required String originalMessageId,
    required String detailType,
    String userMessage = '',
  }) async {
    if (_isDetailLoading) return;

    final pointCost = _getDetailPointCost(detailType);

    if (pointCost <= 0) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('詳細処理のポイント設定を確認できませんでした。')));
      return;
    }

    await _loadPointBalance();

    if (!mounted) return;

    final availablePoints =
        (_pointBalance['available_points'] as num?)?.toInt() ?? 0;
    final balanceAfter = availablePoints - pointCost;
    final hasEnoughPoints = availablePoints >= pointCost;

    Map<String, dynamic>? rewardAdStatus;

    try {
      rewardAdStatus = await _pointApi.getRewardAdEligibility(
        placementCode: 'detail_confirmation_reward',
      );
    } catch (error) {
      debugPrint('詳細確認広告状態取得エラー: $error');
    }

    if (!mounted) return;

    final placementRewardedCount =
        (rewardAdStatus?['placement_rewarded_count'] as num?)?.toInt() ?? 0;
    final placementDailyLimit =
        (rewardAdStatus?['placement_daily_limit'] as num?)?.toInt() ?? 10;
    final cooldownRemainingSeconds =
        (rewardAdStatus?['cooldown_remaining_seconds'] as num?)?.toInt() ?? 0;
    final rewardAdResultStatus =
        rewardAdStatus?['result_status']?.toString() ?? 'error';

    await showDialog<void>(
      context: context,
      builder: (dialogContext) {
        return AlertDialog(
          title: const Text('詳細な回答の作成確認'),
          content: SizedBox(
            width: 420,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text(
                    'より詳しい回答を作成しますか？\n'
                    '実行するにはポイントを消費します。',
                  ),
                  const SizedBox(height: 16),
                  Text(
                    '必要ポイント：'
                    '${_formatPointNumber(pointCost)}pt',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  Text(
                    '現在のポイント：'
                    '${_formatPointNumber(availablePoints)}pt',
                    style: const TextStyle(fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 8),
                  if (hasEnoughPoints)
                    Text(
                      '実行後のポイント残高：'
                      '${_formatPointNumber(balanceAfter)}pt',
                    )
                  else
                    Text(
                      'ポイントが不足しています。'
                      'あと${_formatPointNumber(pointCost - availablePoints)}pt必要です。',
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                      ),
                    ),
                  const Divider(height: 32),
                  const Text(
                    '🎬 ポイントを増やす',
                    style: TextStyle(fontWeight: FontWeight.bold),
                  ),
                  const SizedBox(height: 8),
                  const Text('動画広告を最後まで視聴するとポイントを獲得できます。'),
                  Text(
                    '本日の視聴：'
                    '$placementRewardedCount / $placementDailyLimit回',
                  ),
                  if (rewardAdResultStatus == 'cooldown_active')
                    Text(
                      '次回視聴まで：'
                      '${(cooldownRemainingSeconds ~/ 60).toString().padLeft(2, '0')}:'
                      '${(cooldownRemainingSeconds % 60).toString().padLeft(2, '0')}',
                    )
                  else if (rewardAdResultStatus ==
                      'placement_daily_limit_reached')
                    const Text('この画面からの本日の視聴上限に達しています。')
                  else if (rewardAdResultStatus == 'total_daily_limit_reached')
                    const Text('本日の動画広告の視聴上限に達しています。')
                  else if (rewardAdResultStatus == 'error')
                    const Text('広告の視聴状況を確認できませんでした。'),
                  const SizedBox(height: 8),
                  const SizedBox(
                    width: double.infinity,
                    child: OutlinedButton(
                      onPressed: null,
                      child: Text('🎬 動画を視聴してポイント獲得'),
                    ),
                  ),
                  const SizedBox(height: 4),
                  const Text('現在は広告機能の準備中です。'),
                ],
              ),
            ),
          ),
          actions: hasEnoughPoints
              ? [
                  TextButton(
                    onPressed: () => Navigator.of(dialogContext).pop(),
                    child: const Text('キャンセル'),
                  ),
                  FilledButton(
                    onPressed: () {
                      Navigator.of(dialogContext).pop();
                      _executeDetailRequest(
                        originalMessageId: originalMessageId,
                        detailType: detailType,
                        userMessage: userMessage,
                      );
                    },
                    child: Text('${_formatPointNumber(pointCost)}ptを使って開始'),
                  ),
                ]
              : [
                  TextButton(
                    onPressed: () => Navigator.of(dialogContext).pop(),
                    child: const Text('閉じる'),
                  ),
                ],
        );
      },
    );
  }
  //================================================

  // 確認済みの詳細処理を実行する
  Future<void> _executeDetailRequest({
    required String originalMessageId,
    required String detailType,
    String userMessage = '',
  }) async {
    if (_isDetailLoading) return;

    setState(() {
      _isDetailLoading = true;
    });

    try {
      final result = await _normalChatApi.getDetail(
        originalMessageId: originalMessageId,
        detailType: detailType,
        userMessage: userMessage,
      );
      final status = result['status']?.toString() ?? '';
      final pointStatus = result['point_status']?.toString() ?? '';

      if (!mounted) return;

      if (status == 'success' || status == 'already_exists') {
        await _loadPointBalance();
        await _loadNormalChatMessages();

        if (!mounted) return;

        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              status == 'success' ? '詳細回答を作成しました。' : '保存済みの詳細回答を表示しました。',
            ),
          ),
        );

        _scrollToBottom();
        return;
      }

      final message = switch (status) {
        'original_message_not_found' => '元の質問または簡易回答を確認できませんでした。',
        'processing_type_mismatch' => 'この回答では選択した詳細処理を利用できません。',
        'generation_error' => '詳細回答を作成できませんでした。',
        'point_processing_error' => '詳細回答は保存されましたが、ポイント処理を確認できませんでした。',
        _ => '詳細回答を取得できませんでした。',
      };

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            pointStatus.isEmpty ? message : '$message（$pointStatus）',
          ),
        ),
      );
    } catch (error) {
      debugPrint('詳細回答取得エラー: $error');

      if (!mounted) return;

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('詳細回答を取得できませんでした。')));
    } finally {
      if (mounted) {
        setState(() {
          _isDetailLoading = false;
        });
      }
    }
  }
  //================================================

  // 指定した会話ターンを保存する
  Future<void> _saveChat(String messageId) async {
    if (messageId.isEmpty || _savingChatMessageId != null) {
      return;
    }

    setState(() {
      _savingChatMessageId = messageId;
    });

    try {
      final result = await _savedChatApi.saveChat(originalMessageId: messageId);
      final resultStatus = result['result_status']?.toString() ?? 'error';
      final savedCount = (result['saved_count'] as num?)?.toInt() ?? 0;
      final saveLimit = (result['save_limit'] as num?)?.toInt() ?? 0;

      if (!mounted) {
        return;
      }

      if (resultStatus == 'saved' || resultStatus == 'already_saved') {
        setState(() {
          _savedChatMessageIds.add(messageId);
        });
      }

      final message = switch (resultStatus) {
        'saved' => '✅ 会話を保存しました（$savedCount / $saveLimit件）',
        'already_saved' => 'この会話はすでに保存されています。',
        'feature_unavailable' => 'ライトプラン以上、または会話保存枠の購入で利用できます。',
        'limit_reached' =>
          '保存上限（$saveLimit件）に達しています。'
              '不要な保存済みの会話を削除してから、もう一度お試しください。',
        'message_not_found' => '保存対象の会話を確認できませんでした。',
        'invalid_message_id' => '会話IDを確認できませんでした。',
        _ => '会話を保存できませんでした。',
      };

      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      debugPrint('会話保存エラー: $error');

      if (!mounted) {
        return;
      }

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('会話を保存できませんでした。')));
    } finally {
      if (mounted) {
        setState(() {
          _savingChatMessageId = null;
        });
      }
    }
  }
  //================================================

  // 通常会話を送信し、通信断でも表示中のメッセージを保持する
  Future<void> _sendNormalChat(String inputText) async {
    setState(() {
      _isLoading = true;
    });

    _controller.clear();
    _scrollToBottom();

    try {
      // 初回送信でUUIDを生成し、再送時は同じIDを使用する
      _normalChatRequestId ??= const Uuid().v4();

      final response = await _normalChatApi.sendMessage(
        inputText,
        requestId: _normalChatRequestId!,
      );

      final reply = response['reply']?.toString().trim() ?? '';

      if (!mounted) return;

      if (reply.isEmpty) {
        _lastFailedInput = inputText;

        setState(() {
          _messages.removeWhere(
            (message) =>
                message.startsWith('$_conciergeName: 回答を取得できませんでした。'),
          );
          _messages.add('$_conciergeName: 回答を取得できませんでした。');
        });

        _scrollToBottom();
        return;
      }

      // 回答取得済みなので、AIの再生成を防ぐ
      _normalChatRequestId = null;
      _lastFailedInput = null;

      // 今回の回答に対応するmessage_idを取得する
      final responseMessageId =
          response['message_id']?.toString().trim() ?? '';
      
      // 履歴未反映の通常会話を管理対象に登録する
      if (responseMessageId.isNotEmpty) {
        final displayedUserMessage = '$_displayUserName: $inputText';
        final displayedReply = '$_conciergeName: $reply';

        _pendingNormalChatMessages[responseMessageId] = [
          displayedUserMessage,
          displayedReply,
        ];
      }

      // 履歴取得に成功するまで一時表示を削除しない
      final historyLoaded = await _loadNormalChatMessages();

      if (!mounted) return;

      // 今回の質問とAI回答がDB履歴に存在するか確認する
      final matchingMessages = _historyMessages.where(
        (message) =>
            responseMessageId.isNotEmpty &&
            message['message_id']?.toString() == responseMessageId,
      );

      final userSaved = matchingMessages.any(
        (message) =>
            message['role'] == 'user' &&
            message['content']?.toString() == inputText,
      );

      final assistantSaved = matchingMessages.any(
        (message) =>
            message['role'] == 'assistant' &&
            (message['content']?.toString().trim() ?? '').isNotEmpty,
      );

      final historyConfirmed =
          historyLoaded && userSaved && assistantSaved;

      setState(() {
        final displayedUserMessage = '$_displayUserName: $inputText';
        final displayedReply = '$_conciergeName: $reply';

        // 今回の質問と回答がDB履歴に存在する場合だけ一時表示を削除
        if (historyConfirmed) {
          _messages.removeWhere(
            (message) =>
                message == displayedUserMessage ||
                message == displayedReply ||
                message.startsWith(
                  '$_conciergeName: 回答を取得できませんでした。',
                ),
          );
        } else {
          // 履歴が未確認の場合は質問と取得済み回答を保持する
          _messages.removeWhere(
            (message) =>
                message.startsWith(
                  '$_conciergeName: 回答を取得できませんでした。',
                ),
          );

          if (!_messages.contains(displayedUserMessage)) {
            _messages.add(displayedUserMessage);
          }

          if (!_messages.contains(displayedReply)) {
            _messages.add(displayedReply);
          }
        }
      });

      _scrollToBottom();
    } catch (error) {
      debugPrint('通常会話エラー: $error');

      if (!mounted) return;

      final statusCode =
          error is NormalChatApiException ? error.statusCode : null;

      final isAuthError = statusCode == 401 || statusCode == 403;

      setState(() {
        // 認証エラーでは再試行を停止する
        if (isAuthError) {
          _lastFailedInput = null;
          _normalChatRequestId = null;
        } else {
          // 通信断・タイムアウト・503では再試行情報を保持する
          _lastFailedInput = inputText;
        }

        _messages.removeWhere(
          (message) =>
              message.startsWith('$_conciergeName: 回答を取得できませんでした。'),
        );

        final errorMessage = switch (statusCode) {
          401 => 'ログイン情報を確認できませんでした。再ログインしてください。',
          403 => 'アカウント情報を確認できませんでした。管理者にお問い合わせください。',
          503 => 'サーバーに一時的な問題が発生しています。時間をおいて再試行してください。',
          _ => '回答を取得できませんでした。接続を確認して、もう一度お試しください。',
        };

        _messages.add('$_conciergeName: $errorMessage');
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
  //================================================

  Future<void> _executeCalculation(
    String inputText, {
    bool addUserMessage = true,
    String? leadingAssistantContent,
    String? historyUserContent,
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
        caseId: _activeCaseId,
        caseName: _activeCaseName ?? '',
        historyUserContent: historyUserContent,
        leadingAssistantContent: leadingAssistantContent,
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

      if (response.status == 'missing_fields' && reply != null) {
        await _api.saveConversationTurn(
          userContent: historyUserContent ?? inputText,
          assistantContent: reply,
        );

        if (!mounted) return;

        setState(() {
          _calculationPending = true;
          _messages.clear();
        });

        await _loadNormalChatMessages();

        if (!mounted) return;

        _scrollToBottom();
        return;
      }

      if (response.status == 'success') {
        setState(() {
          _calculationPending = true;
          _messages.clear();
        });

        await _loadNormalChatMessages();

        if (!mounted) return;

        _scrollToBottom();
        return;
      }

      setState(() {
        _messages.add('$_conciergeName: ${reply ?? '回答を取得できませんでした。'}');

        if (response.status == 'missing_fields' ||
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
  //================================================

  Future<void> _send() async {
    final text = _controller.text.trim();
    final retryText = text.isEmpty ? _lastFailedInput : null;
    final inputText = retryText ?? text;

    // 新しい入力では前回のリクエストIDを引き継がない
    if (retryText == null && text.isNotEmpty) {
      _normalChatRequestId = null;
    }

    if (inputText.isEmpty || _isLoading) return;

    if ((_selectingCase || _calculationPending) &&
        _isFinishCommand(inputText)) {
      _finishCalculation(userContent: inputText);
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

    // 直前のAI回答に対する詳細依頼を処理する
    if (retryText == null &&
        !_isDetailLoading &&
        _messages.isEmpty &&
        !_selectingCase &&
        _isDetailRequestMessage(inputText)) {
      final turns = _normalChatTurns;
      if (turns.isNotEmpty) {
        final lastTurn = turns.last;
        final messageId = lastTurn['message_id']?.toString() ?? '';
        final processingType = lastTurn['processing_type']?.toString() ?? '';
        final parentMessageId = lastTurn['parent_message_id']?.toString() ?? '';
        final userContent = lastTurn['user_content']?.toString() ?? '';
        final assistantContent =
            lastTurn['assistant_content']?.toString() ?? '';
        final detailType = _getDetailType(processingType);
        final calculationResult = lastTurn['general_calculation_result'];
        final isCalculationSuccess =
            processingType != 'real_estate_calculation' ||
            (calculationResult is Map &&
                calculationResult['status'] == 'success' &&
                calculationResult['calculation_type'] == 'real_estate_sale');

        if (messageId.isNotEmpty &&
            userContent.isNotEmpty &&
            assistantContent.isNotEmpty &&
            parentMessageId.isEmpty &&
            lastTurn['detail_completed'] != true &&
            detailType != null &&
            isCalculationSuccess) {
          _controller.clear();
          await _showDetailConfirmationDialog(
            originalMessageId: messageId,
            detailType: detailType,
            userMessage: inputText,
          );
          return;
        }
      }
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
  //================================================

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
      appBar: AppBar(
        centerTitle: true,
        backgroundColor: _colorTheme.backgroundColors.first,
        foregroundColor: _colorTheme.textColor,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(1),
          child: Container(height: 1, color: _colorTheme.borderColor),
        ),
        leading: widget.onMenuPressed == null
            ? null
            : IconButton(
                onPressed: widget.onMenuPressed,
                icon: const Icon(Icons.menu),
                tooltip: 'メニュー',
              ),
        title: const Text(
          'Sync-Lnk // AI',
          style: TextStyle(
            fontSize: 24,
            fontWeight: FontWeight.w700,
            fontStyle: FontStyle.italic,
            letterSpacing: 2,
          ),
        ),

        actions: [
          TextButton(
            onPressed: _showPointDetailDialog,
            child: Text(
              '${(_pointBalance['available_points'] as num?)?.toInt() ?? 0} pt',
              style: const TextStyle(fontWeight: FontWeight.bold),
            ),
          ),
          const SizedBox(width: 8),
        ],
      ),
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
              child: ListView(
                controller: _scrollController,
                padding: const EdgeInsets.only(bottom: 16),
                children: [
                  ..._normalChatTurns.map(
                    (turn) => RepaintBoundary(
                      key: ValueKey(turn['message_id']?.toString() ?? ''),
                      child: _buildNormalChatTurn(turn),
                    ),
                  ),

                  // 不動産計算中や通信エラーなど、DB履歴へ移行していない一時表示
                  ..._messages.map(
                    (message) => Padding(
                      padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
                      child: Text(
                        message,
                        style: TextStyle(color: _colorTheme.textColor),
                      ),
                    ),
                  ),
                ],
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
                            : 'メッセージを入力',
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
