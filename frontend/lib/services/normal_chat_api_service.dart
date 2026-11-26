import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

class NormalChatApiService {
  NormalChatApiService({required this.baseUrl});

  final String baseUrl;

  Future<Map<String, dynamic>> sendMessage(String userInput) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/normal-chat'),
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $accessToken',
      },
      body: jsonEncode({
        'user_input': userInput,
      }),
    );

    final body = jsonDecode(
      utf8.decode(response.bodyBytes),
    );

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '通常会話の回答を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);

    return responseData;
  }
}