import 'package:material_ui/material_ui.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

import 'config/app_config.dart';
import 'screens/login_screen.dart';
import 'screens/app_shell.dart';
import 'dart:async';


Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  if (AppConfig.supabaseUrl.isEmpty || AppConfig.supabaseAnonKey.isEmpty) {
    throw StateError('SUPABASE_URLまたはSUPABASE_ANON_KEYが設定されていません');
  }

  await Supabase.initialize(
    url: AppConfig.supabaseUrl,
    publishableKey: AppConfig.supabaseAnonKey,
  );

  runApp(const MyApp());
}

// Supabaseの認証状態を監視して表示画面を切り替える
class MyApp extends StatefulWidget {
  const MyApp({super.key});
  @override
  State<MyApp> createState() => _MyAppState();
}
//================================================

// 認証状態の変化に応じてログイン画面とアプリ画面を切り替える
class _MyAppState extends State<MyApp> {
  late final StreamSubscription<AuthState> _authSubscription;
  bool _isAuthenticated = false;

  @override
  void initState() {
    super.initState();
    final auth = Supabase.instance.client.auth;
    _isAuthenticated = auth.currentSession != null;
    debugPrint(
      '認証期限: ${auth.currentSession?.expiresAt} / '
      '現在: ${DateTime.now().millisecondsSinceEpoch ~/ 1000}',
    );
    _authSubscription = auth.onAuthStateChange.listen((data) {
      if (!mounted) return;
      switch (data.event) {
        case AuthChangeEvent.signedIn:
          setState(() => _isAuthenticated = true);
          break;
        case AuthChangeEvent.signedOut:
          setState(() => _isAuthenticated = false);
          break;
        case AuthChangeEvent.tokenRefreshed:
          debugPrint('認証トークン更新成功');
          break;
        default:
          break;
      }
    });
  }

  @override
  void dispose() {
    _authSubscription.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'My AI Concierge',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: Colors.deepPurple),
      ),
      home: _isAuthenticated ? const AppShell() : const LoginScreen(),
    );
  }
}
