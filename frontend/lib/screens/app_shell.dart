import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'chat_screen.dart';
import 'memory_screen.dart';

import '../config/app_config.dart';
import '../services/user_settings_api_service.dart';
import '../theme/app_color_theme.dart';

class AppShell extends StatefulWidget {
  const AppShell({super.key});

  @override
  State<AppShell> createState() => _AppShellState();
}

class _AppShellState extends State<AppShell> {
  final _scaffoldKey = GlobalKey<ScaffoldState>();
  final _settingsApi = UserSettingsApiService(baseUrl: AppConfig.apiBaseUrl);
  String _themeColor = 'パステル';

  AppColorTheme get _colorTheme => AppColorTheme.fromName(_themeColor);

  int _selectedIndex = 0;

  static const _destinations = [
    NavigationRailDestination(
      icon: Icon(Icons.chat_bubble_outline),
      selectedIcon: Icon(Icons.chat_bubble),
      label: Text('トークルーム'),
    ),
    NavigationRailDestination(
      icon: Icon(Icons.psychology_outlined),
      selectedIcon: Icon(Icons.psychology),
      label: Text('記憶ルーム'),
    ),
    NavigationRailDestination(
      icon: Icon(Icons.folder_outlined),
      selectedIcon: Icon(Icons.folder),
      label: Text('計画ルーム'),
    ),
    NavigationRailDestination(
      icon: Icon(Icons.palette_outlined),
      selectedIcon: Icon(Icons.palette),
      label: Text('話し方・見た目設定'),
    ),
  ];

  // 保存済みのテーマ設定を取得する
  Future<void> _loadThemeColor() async {
    try {
      final settings = await _settingsApi.getSettings();

      if (!mounted) {
        return;
      }

      setState(() {
        _themeColor = settings['theme_color']?.toString() ?? 'パステル';
      });
    } catch (error) {
      debugPrint('共通テーマ取得エラー: $error');
    }
  }

  @override
  void initState() {
    super.initState();
    _loadThemeColor();
  }

  // 選択中の画面を変更する
  void _selectScreen(int index) {
    setState(() {
      _selectedIndex = index;
    });

    if (_scaffoldKey.currentState?.isDrawerOpen == true) {
      Navigator.of(context).pop();
    }
  }

  // ログアウトし、画面切り替えはMyAppの認証監視に任せる
  Future<void> _logout() async {
    try {
      await Supabase.instance.client.auth.signOut();
    } catch (error) {
      debugPrint('ログアウトエラー: $error');
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('ログアウトできませんでした。もう一度お試しください。')),
      );
    }
  }
  //================================================

  // 未移植画面の仮表示を作成する
  Widget _buildPlaceholder({
    required String title,
    required String description,
    required IconData icon,
  }) {
    return Scaffold(
      appBar: AppBar(
        centerTitle: true,
        backgroundColor: _colorTheme.backgroundColors.first,
        foregroundColor: _colorTheme.textColor,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        leading: IconButton(
          onPressed: () => _scaffoldKey.currentState?.openDrawer(),
          icon: const Icon(Icons.menu),
          tooltip: 'メニュー',
        ),
        title: Text(title),
      ),
      body: Container(
        width: double.infinity,
        height: double.infinity,
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: _colorTheme.backgroundColors,
          ),
        ),
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(icon, size: 56),
                const SizedBox(height: 16),
                Text(title, style: Theme.of(context).textTheme.headlineSmall),
                const SizedBox(height: 8),
                Text(description, textAlign: TextAlign.center),
              ],
            ),
          ),
        ),
      ),
    );
  }

  // 選択中の画面を返す
  Widget _buildSelectedScreen({required bool showMenuButton}) {
    return switch (_selectedIndex) {
      0 => ChatScreen(
        onMenuPressed: showMenuButton
            ? () => _scaffoldKey.currentState?.openDrawer()
            : null,
      ),
      1 => MemoryScreen(
        onMenuPressed: () => _scaffoldKey.currentState?.openDrawer(),
        colorTheme: _colorTheme,
      ),
      2 => _buildPlaceholder(
        title: '計画ルーム',
        description: '計画ルームは未移植です。',
        icon: Icons.folder_outlined,
      ),
      3 => _buildPlaceholder(
        title: '話し方・見た目設定',
        description: '設定画面は未移植です。',
        icon: Icons.palette_outlined,
      ),
      _ => const SizedBox.shrink(),
    };
  }

  // 共通メニューのDrawerを作成する
  Widget _buildDrawer() {
    return Drawer(
      backgroundColor: Colors.transparent,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.only(
          topRight: Radius.circular(16),
          bottomRight: Radius.circular(16),
        ),
      ),
      child: Container(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: _colorTheme.backgroundColors,
          ),
          borderRadius: const BorderRadius.only(
            topRight: Radius.circular(16),
            bottomRight: Radius.circular(16),
          ),
        ),
        child: SafeArea(
          child: Column(
            children: [
              ListTile(
                leading: Icon(Icons.auto_awesome, color: _colorTheme.textColor),
                title: Text(
                  'Sync-Lnk // AI',
                  style: TextStyle(
                    color: _colorTheme.textColor,
                    fontWeight: FontWeight.bold,
                    fontStyle: FontStyle.italic,
                  ),
                ),
              ),
              Divider(color: _colorTheme.borderColor),
              for (var index = 0; index < _destinations.length; index++)
                ListTile(
                  selected: _selectedIndex == index,
                  selectedTileColor: _colorTheme.cardColor,
                  iconColor: _colorTheme.textColor,
                  textColor: _colorTheme.textColor,
                  selectedColor: _colorTheme.textColor,
                  leading: _destinations[index].icon,
                  title: _destinations[index].label,
                  onTap: () => _selectScreen(index),
                ),
              const Spacer(),
              Divider(color: _colorTheme.borderColor),
              ListTile(
                iconColor: _colorTheme.textColor,
                textColor: _colorTheme.textColor,
                leading: const Icon(Icons.logout),
                title: const Text('ログアウト'),
                onTap: _logout,
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      key: _scaffoldKey,
      drawer: _buildDrawer(),
      body: _buildSelectedScreen(showMenuButton: true),
    );
  }

}
