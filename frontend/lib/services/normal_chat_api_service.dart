import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';


// 通常会話APIのHTTPエラー情報を保持する
class NormalChatApiException implements Exception {
  NormalChatApiException(this.statusCode, this.message);

  final int statusCode;
  final String message;

  @override
  String toString() => message;
}
//================================================

class NormalChatApiService {
  NormalChatApiService({required this.baseUrl});

  final String baseUrl;

  Future<Map<String, dynamic>> sendMessage(
    String userInput, {
    String requestId = '',
  }) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http
        .post(
          Uri.parse('$baseUrl/api/v1/normal-chat'),
          headers: {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer $accessToken',
          },
          body: jsonEncode({'user_input': userInput, 'request_id': requestId}),
        )
        .timeout(const Duration(seconds: 120));

    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;

      throw NormalChatApiException(
        response.statusCode,
        detail?.toString() ?? '通常会話の回答を取得できませんでした',
      );
    }

    final responseData = Map<String, dynamic>.from(body as Map);

    return responseData;
  }
  //==========================================

  // 元の簡易回答を指定された詳細処理で再生成する
  Future<Map<String, dynamic>> getDetail({
    required String originalMessageId,
    required String detailType,
    String userMessage = '',
  }) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/normal-chat/detail'),
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $accessToken',
      },
      body: jsonEncode({
        'original_message_id': originalMessageId,
        'detail_type': detailType,
        'user_message': userMessage,
      }),
    );

    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '詳細回答を取得できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //==========================================

  // 通常会話ルームの直近メッセージを古い順で取得する
  Future<List<Map<String, dynamic>>> getMessages({int limit = 100}) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final safeLimit = limit.clamp(1, 100);
    final uri = Uri.parse('$baseUrl/api/v1/normal-chat/messages')
        .replace(queryParameters: {'limit': safeLimit.toString()});

    final response = await http.get(
      uri,
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '会話履歴を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);
    final messages = responseData['messages'] as List? ?? [];

    return messages
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
  //================================================
}
