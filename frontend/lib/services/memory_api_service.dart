import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

class MemoryApiService {
  MemoryApiService({required this.baseUrl});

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
  //==========================================

  // 長期記憶と閲覧・編集権限を取得する
  Future<Map<String, dynamic>> getMemoryRoom() async {
    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/memories/room'),
      headers: _getHeaders(),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '長期記憶を取得できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //==========================================

  // 長期記憶の要約全体を更新する
  Future<Map<String, dynamic>> updateSummaryMemory({
    required int memoryId,
    required String fact,
  }) async {
    final response = await http.patch(
      Uri.parse('$baseUrl/api/v1/memories/$memoryId'),
      headers: _getHeaders(),
      body: jsonEncode({'fact': fact}),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '長期記憶を更新できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //==========================================
}
