import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

class SavedChatApiService {
  SavedChatApiService({required this.baseUrl});

  final String baseUrl;

  // 認証ヘッダーを取得する
  Map<String, String> _getHeaders() {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    return {
      'Content-Type': 'application/json',
      'Authorization': 'Bearer $accessToken',
    };
  }
  //================================================

  // 会話保存の上限・現在数・残数を取得する
  Future<Map<String, dynamic>> getStatus() async {
    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/saved-chats/status'),
      headers: _getHeaders(),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '会話保存状況を取得できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //================================================

  // 元の会話ターンを保存する
  Future<Map<String, dynamic>> saveChat({
    required String originalMessageId,
  }) async {
    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/saved-chats'),
      headers: _getHeaders(),
      body: jsonEncode({'original_message_id': originalMessageId}),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '会話を保存できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //================================================

  // 保存済みの会話を新しい順で取得する
  Future<List<Map<String, dynamic>>> getSavedChats() async {
    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/saved-chats'),
      headers: _getHeaders(),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '保存済みの会話を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);
    final savedChats = responseData['saved_chats'] as List? ?? [];

    return savedChats
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
  //================================================

  // 指定された保存会話を削除する
  Future<Map<String, dynamic>> deleteSavedChat(int chatId) async {
    final response = await http.delete(
      Uri.parse('$baseUrl/api/v1/saved-chats/$chatId'),
      headers: _getHeaders(),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '保存済みの会話を削除できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //================================================
}
