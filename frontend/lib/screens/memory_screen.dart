import 'package:material_ui/material_ui.dart';

import '../config/app_config.dart';
import '../services/memory_api_service.dart';
import '../services/saved_chat_api_service.dart';
import '../theme/app_color_theme.dart';

class MemoryScreen extends StatefulWidget {
  const MemoryScreen({
    super.key,
    required this.onMenuPressed,
    required this.colorTheme,
  });

  final VoidCallback onMenuPressed;
  final AppColorTheme colorTheme;

  @override
  State<MemoryScreen> createState() => _MemoryScreenState();
}

class _MemoryScreenState extends State<MemoryScreen>
    with SingleTickerProviderStateMixin {
  final _memoryApi = MemoryApiService(baseUrl: AppConfig.apiBaseUrl);
  final _savedChatApi = SavedChatApiService(baseUrl: AppConfig.apiBaseUrl);

  late final TabController _tabController;

  List<Map<String, dynamic>> _memories = [];
  bool _canEditMemory = false;
  bool _isLoadingMemories = true;
  String? _editingMemoryTitle;
  bool _isUpdatingMemory = false;
  final _memoryEditorController = TextEditingController();

  List<Map<String, dynamic>> _savedChats = [];
  Map<String, dynamic> _savedChatStatus = {};
  bool _isLoadingSavedChats = true;
  int? _deletingChatId;

  @override
  void initState() {
    super.initState();
    _tabController = TabController(length: 2, vsync: this);
    _loadMemories();
    _loadSavedChatData();
  }

  @override
  void dispose() {
    _tabController.dispose();
    _memoryEditorController.dispose();
    super.dispose();
  }

  // 長期記憶と編集権限を取得する
  Future<void> _loadMemories() async {
    try {
      final result = await _memoryApi.getMemoryRoom();

      if (!mounted) {
        return;
      }

      final memories = result['memories'] as List? ?? [];

      setState(() {
        _memories = memories
            .map((item) => Map<String, dynamic>.from(item as Map))
            .toList();
        _canEditMemory = result['can_edit'] == true;
        _isLoadingMemories = false;
      });
    } catch (error) {
      debugPrint('長期記憶取得エラー: $error');

      if (!mounted) {
        return;
      }

      setState(() {
        _isLoadingMemories = false;
      });

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('長期記憶を取得できませんでした。')));
    }
  }
  //===========================================================

  // 保存状況と保存済み会話を取得する
  Future<void> _loadSavedChatData() async {
    try {
      final results = await Future.wait([
        _savedChatApi.getStatus(),
        _savedChatApi.getSavedChats(),
      ]);

      if (!mounted) {
        return;
      }

      setState(() {
        _savedChatStatus = results[0] as Map<String, dynamic>;
        _savedChats = results[1] as List<Map<String, dynamic>>;
        _isLoadingSavedChats = false;
      });
    } catch (error) {
      debugPrint('記憶ルーム取得エラー: $error');

      if (!mounted) {
        return;
      }

      setState(() {
        _isLoadingSavedChats = false;
      });

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('記憶ルームの情報を取得できませんでした。')));
    }
  }
  //===========================================================

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        centerTitle: true,
        backgroundColor: widget.colorTheme.backgroundColors.first,
        foregroundColor: widget.colorTheme.textColor,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        leading: IconButton(
          onPressed: widget.onMenuPressed,
          icon: const Icon(Icons.menu),
          tooltip: 'メニュー',
        ),
        title: const Text('記憶ルーム'),
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(49),
          child: Column(
            children: [
              Container(height: 1, color: widget.colorTheme.borderColor),
              TabBar(
                controller: _tabController,
                labelColor: widget.colorTheme.textColor,
                unselectedLabelColor: widget.colorTheme.textColor.withValues(
                  alpha: 0.65,
                ),
                indicatorColor: widget.colorTheme.borderColor,
                tabs: const [
                  Tab(icon: Icon(Icons.psychology_outlined), text: 'AIの長期記憶'),
                  Tab(icon: Icon(Icons.bookmark_outline), text: '保存した会話'),
                ],
              ),
            ],
          ),
        ),
      ),
      body: Container(
        width: double.infinity,
        height: double.infinity,
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: widget.colorTheme.backgroundColors,
          ),
        ),
        child: TabBarView(
          controller: _tabController,
          children: [_buildLongTermMemoryTab(), _buildSavedChatsTab()],
        ),
      ),
    );
  }
  //===========================================================

  // 編集したブロックを反映して長期記憶の要約全体を更新する
  Future<void> _updateMemoryBlock({
    required int memoryId,
    required String targetTitle,
    required List<Map<String, String>> memoryBlocks,
  }) async {
    final editedContent = _memoryEditorController.text.trim();

    if (editedContent.isEmpty || _isUpdatingMemory) {
      return;
    }

    setState(() {
      _isUpdatingMemory = true;
    });

    final rebuiltBlocks = memoryBlocks.map((block) {
      return {
        'title': block['title'] ?? '',
        'content': block['title'] == targetTitle
            ? editedContent
            : block['content'] ?? '',
      };
    }).toList();

    final rebuiltSummary = rebuiltBlocks
        .map((block) {
          return '・${block['title']}:\n${block['content']}';
        })
        .join('\n\n');

    try {
      final result = await _memoryApi.updateSummaryMemory(
        memoryId: memoryId,
        fact: '【記憶の要約サマリー】\n$rebuiltSummary',
      );
      final resultStatus = result['result_status']?.toString() ?? 'error';

      if (!mounted) {
        return;
      }

      if (resultStatus == 'updated') {
        setState(() {
          _editingMemoryTitle = null;
          _memoryEditorController.clear();
        });

        await _loadMemories();

        if (!mounted) {
          return;
        }

        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('長期記憶を更新しました。')));
        return;
      }

      final message = switch (resultStatus) {
        'feature_unavailable' => '記憶の編集はライトプラン以上で利用できます。',
        'invalid_fact' => '更新する内容を入力してください。',
        'not_found' => '更新対象の長期記憶を確認できませんでした。',
        _ => '長期記憶を更新できませんでした。',
      };

      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    } catch (error) {
      debugPrint('長期記憶更新エラー: $error');

      if (!mounted) {
        return;
      }

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('長期記憶を更新できませんでした。')));
    } finally {
      if (mounted) {
        setState(() {
          _isUpdatingMemory = false;
        });
      }
    }
  }
  //===========================================================

  // 長期記憶の要約をタイトル単位のブロックへ分解する
  List<Map<String, String>> _parseSummaryMemoryBlocks(String summaryText) {
    final blocks = <Map<String, String>>[];
    String? currentTitle;
    var currentLines = <String>[];

    for (final line in summaryText.split('\n')) {
      final text = line.trim();

      if (text.isEmpty) {
        continue;
      }

      if (text.startsWith('・') && text.endsWith(':')) {
        if (currentTitle != null) {
          blocks.add({
            'title': currentTitle,
            'content': currentLines.join('\n'),
          });
        }

        currentTitle = text.replaceAll('・', '').replaceAll(':', '').trim();
        currentLines = [];
      } else {
        currentLines.add(text);
      }
    }

    if (currentTitle != null) {
      blocks.add({'title': currentTitle, 'content': currentLines.join('\n')});
    }

    return blocks;
  }
  //===========================================================

  // 長期記憶をタイトル単位の展開表示で表示する
  Widget _buildLongTermMemoryTab() {
    if (_isLoadingMemories) {
      return Center(
        child: CircularProgressIndicator(color: widget.colorTheme.borderColor),
      );
    }

    final summaryMemory = _memories.isNotEmpty ? _memories.first : null;
    final summaryText = summaryMemory?['fact']?.toString() ?? '';
    final displaySummary = summaryText.replaceFirst('【記憶の要約サマリー】', '').trim();
    final memoryBlocks = _parseSummaryMemoryBlocks(displaySummary);

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Text(
          '🧠 現在AIが覚えている長期記憶',
          style: TextStyle(
            color: widget.colorTheme.textColor,
            fontWeight: FontWeight.bold,
            fontSize: 18,
          ),
        ),
        const SizedBox(height: 12),
        if (summaryMemory == null || displaySummary.isEmpty)
          Text(
            'まだ覚えている情報はありません。',
            style: TextStyle(color: widget.colorTheme.textColor),
          )
        else if (memoryBlocks.isEmpty)
          Text(
            displaySummary,
            style: TextStyle(color: widget.colorTheme.textColor),
          )
        else
          for (final block in memoryBlocks)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Card(
                margin: EdgeInsets.zero,
                color: widget.colorTheme.cardColor,
                child: Theme(
                  data: Theme.of(context)
                      .copyWith(dividerColor: Colors.transparent),
                  child: ExpansionTile(
                    initiallyExpanded: true,
                    textColor: widget.colorTheme.textColor,
                    collapsedTextColor: widget.colorTheme.textColor,
                    iconColor: widget.colorTheme.textColor,
                    collapsedIconColor: widget.colorTheme.textColor,
                    title: Text(block['title'] ?? ''),
                    childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                    children: [
                      if (_editingMemoryTitle == block['title'])
                        TextField(
                          controller: _memoryEditorController,
                          minLines: 3,
                          maxLines: 8,
                          enabled: !_isUpdatingMemory,
                          style: TextStyle(color: widget.colorTheme.textColor),
                          decoration: InputDecoration(
                            hintText: '内容を編集',
                            filled: true,
                            fillColor: widget.colorTheme.cardColor,
                            border: OutlineInputBorder(
                              borderSide: BorderSide(
                                color: widget.colorTheme.borderColor,
                              ),
                            ),
                            enabledBorder: OutlineInputBorder(
                              borderSide: BorderSide(
                                color: widget.colorTheme.borderColor,
                              ),
                            ),
                            focusedBorder: OutlineInputBorder(
                              borderSide: BorderSide(
                                color: widget.colorTheme.borderColor,
                                width: 2,
                              ),
                            ),
                          ),
                        )
                      else
                        Align(
                          alignment: Alignment.centerLeft,
                          child: Text(
                            block['content'] ?? '',
                            style: TextStyle(
                              color: widget.colorTheme.textColor,
                            ),
                          ),
                        ),
                      const SizedBox(height: 12),
                      if (_editingMemoryTitle == block['title'])
                        Row(
                          mainAxisAlignment: MainAxisAlignment.end,
                          children: [
                            TextButton(
                              onPressed: _isUpdatingMemory
                                  ? null
                                  : () {
                                      setState(() {
                                        _editingMemoryTitle = null;
                                        _memoryEditorController.clear();
                                      });
                                    },
                              child: const Text('キャンセル'),
                            ),
                            const SizedBox(width: 8),
                            FilledButton(
                              onPressed: _isUpdatingMemory
                                  ? null
                                  : () {
                                      final memoryId =
                                          (summaryMemory['id'] as num?)
                                              ?.toInt();

                                      if (memoryId == null) {
                                        ScaffoldMessenger.of(context)
                                            .showSnackBar(
                                              const SnackBar(
                                                content: Text(
                                                  '更新対象の長期記憶を確認できませんでした。',
                                                ),
                                              ),
                                            );
                                        return;
                                      }

                                      _updateMemoryBlock(
                                        memoryId: memoryId,
                                        targetTitle: block['title'] ?? '',
                                        memoryBlocks: memoryBlocks,
                                      );
                                    },
                              child: _isUpdatingMemory
                                  ? const SizedBox(
                                      width: 18,
                                      height: 18,
                                      child: CircularProgressIndicator(
                                        strokeWidth: 2,
                                      ),
                                    )
                                  : const Text('更新'),
                            ),
                          ],
                        )
                      else
                        Align(
                          alignment: Alignment.centerRight,
                          child: OutlinedButton(
                            onPressed: _isUpdatingMemory
                                ? null
                                : () {
                                    if (!_canEditMemory) {
                                      ScaffoldMessenger.of(context)
                                          .showSnackBar(
                                            const SnackBar(
                                              content: Text(
                                                '記憶の編集はライトプラン以上で利用できます。',
                                              ),
                                            ),
                                          );
                                      return;
                                    }

                                    setState(() {
                                      _editingMemoryTitle = block['title'];
                                      _memoryEditorController.text =
                                          block['content'] ?? '';
                                    });
                                  },
                            child: const Text('編集'),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
        const SizedBox(height: 16),
        Divider(color: widget.colorTheme.borderColor),
        const SizedBox(height: 16),
        Text(
          '🧠 長期記憶について',
          style: TextStyle(
            color: widget.colorTheme.textColor,
            fontWeight: FontWeight.bold,
            fontSize: 18,
          ),
        ),
        const SizedBox(height: 12),
        Text(
          'AIは会話の中から、長期的に役立つ情報を整理して記憶しています。',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
        const SizedBox(height: 8),
        Text(
          '記憶量が増えるほど、過去の会話や好み、継続的な話題を'
          'より多く反映した会話が可能になります。',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
        const SizedBox(height: 20),
        Text(
          '🆓 無料プラン：記憶量【小】、閲覧のみ',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
        const SizedBox(height: 12),
        Text(
          '💎 ライトプラン：記憶量【中】、閲覧・編集可',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
        Text(
          'より多くの情報を長期記憶として保持',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
        const SizedBox(height: 12),
        Text(
          '👑 スタンダードプラン：記憶量【大】、閲覧・編集可',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
        Text(
          '更に多くの情報を長期記憶として保持',
          style: TextStyle(color: widget.colorTheme.textColor),
        ),
      ],
    );
  }
  //===========================================================

  // 指定された保存会話を削除する
  Future<void> _deleteSavedChat(int chatId) async {
    if (_deletingChatId != null) {
      return;
    }

    setState(() {
      _deletingChatId = chatId;
    });

    try {
      final result = await _savedChatApi.deleteSavedChat(chatId);
      final resultStatus = result['result_status']?.toString() ?? 'error';

      if (!mounted) {
        return;
      }

      if (resultStatus == 'deleted') {
        await _loadSavedChatData();

        if (!mounted) {
          return;
        }

        ScaffoldMessenger.of(context)
            .showSnackBar(const SnackBar(content: Text('保存されている会話を削除しました。')));
        return;
      }

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('削除対象の会話を確認できませんでした。')));
    } catch (error) {
      debugPrint('保存会話削除エラー: $error');

      if (!mounted) {
        return;
      }

      ScaffoldMessenger.of(context)
          .showSnackBar(const SnackBar(content: Text('保存されている会話を削除できませんでした。')));
    } finally {
      if (mounted) {
        setState(() {
          _deletingChatId = null;
        });
      }
    }
  }
  //===========================================================

  // 保存日時を画面表示用に整形する
  String _formatSavedChatDate(String value) {
    if (value.isEmpty) {
      return '';
    }

    try {
      final dateTime = DateTime.parse(value).toLocal();
      final month = dateTime.month.toString().padLeft(2, '0');
      final day = dateTime.day.toString().padLeft(2, '0');
      final hour = dateTime.hour.toString().padLeft(2, '0');
      final minute = dateTime.minute.toString().padLeft(2, '0');

      return '${dateTime.year}/$month/$day $hour:$minute';
    } catch (_) {
      return value
          .replaceFirst('T', ' ')
          .substring(0, value.length >= 16 ? 16 : value.length);
    }
  }
  //===========================================================

  // 保存状況と保存済み会話を表示する
  Widget _buildSavedChatsTab() {
    if (_isLoadingSavedChats) {
      return Center(
        child: CircularProgressIndicator(color: widget.colorTheme.borderColor),
      );
    }

    final savedCount = (_savedChatStatus['saved_count'] as num?)?.toInt() ?? 0;
    final saveLimit = (_savedChatStatus['save_limit'] as num?)?.toInt() ?? 0;
    final isAvailable = _savedChatStatus['is_available'] == true;

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Text(
          '💬 保存されている会話',
          style: TextStyle(
            color: widget.colorTheme.textColor,
            fontWeight: FontWeight.bold,
            fontSize: 18,
          ),
        ),
        const SizedBox(height: 8),
        if (!isAvailable) ...[
          Text(
            'ここで保存した会話を確認できます。',
            style: TextStyle(color: widget.colorTheme.textColor),
          ),
          const SizedBox(height: 4),
          Text(
            '💎 ライトプラン以上、または会話保存枠の購入で利用できます。',
            style: TextStyle(color: widget.colorTheme.textColor),
          ),
        ] else ...[
          Text(
            '保存数：$savedCount / $saveLimit件',
            style: TextStyle(color: widget.colorTheme.textColor),
          ),
          const SizedBox(height: 4),
          Text(
            'ライトプランは最大5件、'
            'スタンダードプランは最大10件まで保存できます。'
            '購入した追加枠も上限に加算されます。',
            style: TextStyle(color: widget.colorTheme.textColor),
          ),
        ],
        const SizedBox(height: 16),
        Divider(color: widget.colorTheme.borderColor),
        const SizedBox(height: 8),
        if (_savedChats.isEmpty)
          Text(
            '保存されている会話はありません。',
            style: TextStyle(color: widget.colorTheme.textColor),
          )
        else
          for (final chat in _savedChats)
            Card(
              color: widget.colorTheme.cardColor,
              child: ExpansionTile(
                textColor: widget.colorTheme.textColor,
                collapsedTextColor: widget.colorTheme.textColor,
                iconColor: widget.colorTheme.textColor,
                collapsedIconColor: widget.colorTheme.textColor,
                title: Text(
                  chat['title']?.toString().trim().isNotEmpty == true
                      ? chat['title'].toString()
                      : '保存した会話',
                ),
                subtitle: Text(
                  _formatSavedChatDate(chat['created_at']?.toString() ?? ''),
                ),
                childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
                children: [
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      'ユーザー',
                      style: TextStyle(
                        color: widget.colorTheme.textColor,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                  const SizedBox(height: 4),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      chat['user_message']?.toString() ?? '',
                      style: TextStyle(color: widget.colorTheme.textColor),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton.icon(
                      onPressed: _deletingChatId != null
                          ? null
                          : () async {
                              final chatId = (chat['id'] as num?)?.toInt();

                              if (chatId == null) {
                                return;
                              }

                              final shouldDelete = await showDialog<bool>(
                                context: context,
                                builder: (dialogContext) {
                                  return AlertDialog(
                                    title: const Text('保存した会話の削除'),
                                    content: const Text(
                                      'この保存会話を削除しますか？'
                                      '\n削除した会話は元に戻せません。',
                                    ),
                                    actions: [
                                      TextButton(
                                        onPressed: () {
                                          Navigator.of(dialogContext)
                                              .pop(false);
                                        },
                                        child: const Text('キャンセル'),
                                      ),
                                      FilledButton(
                                        onPressed: () {
                                          Navigator.of(dialogContext).pop(true);
                                        },
                                        child: const Text('削除'),
                                      ),
                                    ],
                                  );
                                },
                              );

                              if (shouldDelete == true) {
                                await _deleteSavedChat(chatId);
                              }
                            },
                      icon: _deletingChatId == (chat['id'] as num?)?.toInt()
                          ? const SizedBox(
                              width: 16,
                              height: 16,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Icon(Icons.delete_outline),
                      label: const Text('削除'),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      'AI',
                      style: TextStyle(
                        color: widget.colorTheme.textColor,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                  const SizedBox(height: 4),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      chat['assistant_message']?.toString() ?? '',
                      style: TextStyle(color: widget.colorTheme.textColor),
                    ),
                  ),
                ],
              ),
            ),
      ],
    );
  }
  //===========================================================
}
