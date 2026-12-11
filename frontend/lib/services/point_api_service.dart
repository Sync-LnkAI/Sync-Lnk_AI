import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

class PointApiService {
  PointApiService({required this.baseUrl});

  final String baseUrl;

  // ログイン中ユーザーのポイント残高と累計情報を取得する
  Future<Map<String, dynamic>> getBalance() async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/points/balance'),
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? 'ポイント残高を取得できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //================================================

  // ログイン中ユーザーのポイント履歴を取得する
  Future<List<Map<String, dynamic>>> getTransactions({int limit = 50}) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final safeLimit = limit.clamp(1, 100);
    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/points/transactions?limit=$safeLimit'),
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? 'ポイント履歴を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);
    final transactions = responseData['transactions'] as List? ?? [];

    return transactions
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
  //================================================

  // ログイン中ユーザーが現在利用できる購入済み権利を取得する
  Future<List<Map<String, dynamic>>> getActiveEntitlements() async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/points/entitlements'),
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '購入済み権利を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);
    final entitlements = responseData['entitlements'] as List? ?? [];

    return entitlements
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
  //================================================

  // ログイン中ユーザーが現在利用できる購入単位の追加権利を取得する
  Future<List<Map<String, dynamic>>> getActiveEntitlementGrants() async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.get(
      Uri.parse('$baseUrl/api/v1/points/entitlement-grants'),
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '追加権利を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);
    final grants = responseData['grants'] as List? ?? [];

    return grants
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
  //================================================

  // 購入可能なポイント商品を表示順で取得する
  Future<List<Map<String, dynamic>>> getPointProducts({
    String productCategory = '',
  }) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final queryParameters = <String, String>{};

    if (productCategory.isNotEmpty) {
      queryParameters['product_category'] = productCategory;
    }

    final uri = Uri.parse('$baseUrl/api/v1/points/products')
        .replace(queryParameters: queryParameters);

    final response = await http.get(
      uri,
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? 'ポイント商品を取得できませんでした');
    }

    final responseData = Map<String, dynamic>.from(body as Map);
    final products = responseData['products'] as List? ?? [];

    return products
        .map((item) => Map<String, dynamic>.from(item as Map))
        .toList();
  }
  //================================================

  // ポイントを消費して商品を購入する
  Future<Map<String, dynamic>> purchasePointProduct({
    required String productCode,
    required String operationId,
  }) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/points/products/purchase'),
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $accessToken',
      },
      body: jsonEncode({
        'product_code': productCode,
        'operation_id': operationId,
      }),
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? 'ポイント商品を購入できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //================================================

  // リワード広告の視聴可否と利用状況を取得する
  Future<Map<String, dynamic>> getRewardAdEligibility({
    required String placementCode,
  }) async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final uri = Uri.parse('$baseUrl/api/v1/points/reward-ads/eligibility')
        .replace(queryParameters: {'placement_code': placementCode});

    final response = await http.get(
      uri,
      headers: {'Authorization': 'Bearer $accessToken'},
    );
    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      final detail = body is Map ? body['detail'] : null;
      throw Exception(detail ?? '広告の視聴状況を取得できませんでした');
    }

    return Map<String, dynamic>.from(body as Map);
  }
  //================================================

  // 認証済みユーザーで冪等性RPCを検証する一時テスト関数
  Future<Map<String, dynamic>> testRequestId() async {
    final accessToken =
        Supabase.instance.client.auth.currentSession?.accessToken;

    if (accessToken == null || accessToken.isEmpty) {
      throw Exception('ログイン情報を確認できませんでした');
    }

    final response = await http.post(
      Uri.parse('$baseUrl/api/v1/normal-chat/test-request-id'),
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer $accessToken',
      },
    );

    final body = jsonDecode(utf8.decode(response.bodyBytes));

    if (response.statusCode != 200) {
      throw Exception('RPCテスト失敗: ${response.statusCode} / $body');
    }

    return Map<String, dynamic>.from(body as Map);
  }
}

