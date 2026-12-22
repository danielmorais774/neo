// This is a generated file - do not edit.
//
// Generated from neo_desktop.proto.

// @dart = 3.3

// ignore_for_file: annotate_overrides, camel_case_types, comment_references
// ignore_for_file: constant_identifier_names
// ignore_for_file: curly_braces_in_flow_control_structures
// ignore_for_file: deprecated_member_use_from_same_package, library_prefixes
// ignore_for_file: non_constant_identifier_names, prefer_relative_imports

import 'dart:async' as $async;
import 'dart:core' as $core;

import 'package:grpc/service_api.dart' as $grpc;
import 'package:protobuf/protobuf.dart' as $pb;

import 'neo_desktop.pb.dart' as $0;

export 'neo_desktop.pb.dart';

/// Serviço principal de comunicação Desktop <-> Core
@$pb.GrpcServiceName('neo.desktop.NeoDesktopService')
class NeoDesktopServiceClient extends $grpc.Client {
  /// The hostname for this service.
  static const $core.String defaultHost = '';

  /// OAuth scopes needed for the client.
  static const $core.List<$core.String> oauthScopes = [
    '',
  ];

  NeoDesktopServiceClient(super.channel, {super.options, super.interceptors});

  /// Stream bidirecional para execução de tarefas
  $grpc.ResponseStream<$0.CoreMessage> executeTask(
    $async.Stream<$0.DesktopMessage> request, {
    $grpc.CallOptions? options,
  }) {
    return $createStreamingCall(_$executeTask, request, options: options);
  }

  /// Health check
  $grpc.ResponseFuture<$0.HealthCheckResponse> healthCheck(
    $0.HealthCheckRequest request, {
    $grpc.CallOptions? options,
  }) {
    return $createUnaryCall(_$healthCheck, request, options: options);
  }

  /// Notificações push em tempo real (server-streaming)
  $grpc.ResponseStream<$0.Notification> subscribeNotifications(
    $0.SubscribeRequest request, {
    $grpc.CallOptions? options,
  }) {
    return $createStreamingCall(
        _$subscribeNotifications, $async.Stream.fromIterable([request]),
        options: options);
  }

  /// Acknowledge de uma notificação
  $grpc.ResponseFuture<$0.AckResponse> ackNotification(
    $0.AckRequest request, {
    $grpc.CallOptions? options,
  }) {
    return $createUnaryCall(_$ackNotification, request, options: options);
  }

  /// Responder a um pedido de aprovação de missão
  $grpc.ResponseFuture<$0.MissionPromptAck> respondToMissionPrompt(
    $0.MissionPromptResponse request, {
    $grpc.CallOptions? options,
  }) {
    return $createUnaryCall(_$respondToMissionPrompt, request,
        options: options);
  }

  /// Lista dispositivos conectados ao neo-core via gRPC
  $grpc.ResponseFuture<$0.ListConnectedDevicesResponse> listConnectedDevices(
    $0.ListConnectedDevicesRequest request, {
    $grpc.CallOptions? options,
  }) {
    return $createUnaryCall(_$listConnectedDevices, request, options: options);
  }

  /// Registra um dispositivo (chamado pelo desktop na inicialização)
  $grpc.ResponseFuture<$0.RegisterDeviceResponse> registerDevice(
    $0.RegisterDeviceRequest request, {
    $grpc.CallOptions? options,
  }) {
    return $createUnaryCall(_$registerDevice, request, options: options);
  }

  /// Desregistra um dispositivo (chamado pelo desktop ao fechar)
  $grpc.ResponseFuture<$0.UnregisterDeviceResponse> unregisterDevice(
    $0.UnregisterDeviceRequest request, {
    $grpc.CallOptions? options,
  }) {
    return $createUnaryCall(_$unregisterDevice, request, options: options);
  }

  // method descriptors

  static final _$executeTask =
      $grpc.ClientMethod<$0.DesktopMessage, $0.CoreMessage>(
          '/neo.desktop.NeoDesktopService/ExecuteTask',
          ($0.DesktopMessage value) => value.writeToBuffer(),
          $0.CoreMessage.fromBuffer);
  static final _$healthCheck =
      $grpc.ClientMethod<$0.HealthCheckRequest, $0.HealthCheckResponse>(
          '/neo.desktop.NeoDesktopService/HealthCheck',
          ($0.HealthCheckRequest value) => value.writeToBuffer(),
          $0.HealthCheckResponse.fromBuffer);
  static final _$subscribeNotifications =
      $grpc.ClientMethod<$0.SubscribeRequest, $0.Notification>(
          '/neo.desktop.NeoDesktopService/SubscribeNotifications',
          ($0.SubscribeRequest value) => value.writeToBuffer(),
          $0.Notification.fromBuffer);
  static final _$ackNotification =
      $grpc.ClientMethod<$0.AckRequest, $0.AckResponse>(
          '/neo.desktop.NeoDesktopService/AckNotification',
          ($0.AckRequest value) => value.writeToBuffer(),
          $0.AckResponse.fromBuffer);
  static final _$respondToMissionPrompt =
      $grpc.ClientMethod<$0.MissionPromptResponse, $0.MissionPromptAck>(
          '/neo.desktop.NeoDesktopService/RespondToMissionPrompt',
          ($0.MissionPromptResponse value) => value.writeToBuffer(),
          $0.MissionPromptAck.fromBuffer);
  static final _$listConnectedDevices = $grpc.ClientMethod<
          $0.ListConnectedDevicesRequest, $0.ListConnectedDevicesResponse>(
      '/neo.desktop.NeoDesktopService/ListConnectedDevices',
      ($0.ListConnectedDevicesRequest value) => value.writeToBuffer(),
      $0.ListConnectedDevicesResponse.fromBuffer);
  static final _$registerDevice =
      $grpc.ClientMethod<$0.RegisterDeviceRequest, $0.RegisterDeviceResponse>(
          '/neo.desktop.NeoDesktopService/RegisterDevice',
          ($0.RegisterDeviceRequest value) => value.writeToBuffer(),
          $0.RegisterDeviceResponse.fromBuffer);
  static final _$unregisterDevice = $grpc.ClientMethod<
          $0.UnregisterDeviceRequest, $0.UnregisterDeviceResponse>(
      '/neo.desktop.NeoDesktopService/UnregisterDevice',
      ($0.UnregisterDeviceRequest value) => value.writeToBuffer(),
      $0.UnregisterDeviceResponse.fromBuffer);
}

@$pb.GrpcServiceName('neo.desktop.NeoDesktopService')
abstract class NeoDesktopServiceBase extends $grpc.Service {
  $core.String get $name => 'neo.desktop.NeoDesktopService';

  NeoDesktopServiceBase() {
    $addMethod($grpc.ServiceMethod<$0.DesktopMessage, $0.CoreMessage>(
        'ExecuteTask',
        executeTask,
        true,
        true,
        ($core.List<$core.int> value) => $0.DesktopMessage.fromBuffer(value),
        ($0.CoreMessage value) => value.writeToBuffer()));
    $addMethod(
        $grpc.ServiceMethod<$0.HealthCheckRequest, $0.HealthCheckResponse>(
            'HealthCheck',
            healthCheck_Pre,
            false,
            false,
            ($core.List<$core.int> value) =>
                $0.HealthCheckRequest.fromBuffer(value),
            ($0.HealthCheckResponse value) => value.writeToBuffer()));
    $addMethod($grpc.ServiceMethod<$0.SubscribeRequest, $0.Notification>(
        'SubscribeNotifications',
        subscribeNotifications_Pre,
        false,
        true,
        ($core.List<$core.int> value) => $0.SubscribeRequest.fromBuffer(value),
        ($0.Notification value) => value.writeToBuffer()));
    $addMethod($grpc.ServiceMethod<$0.AckRequest, $0.AckResponse>(
        'AckNotification',
        ackNotification_Pre,
        false,
        false,
        ($core.List<$core.int> value) => $0.AckRequest.fromBuffer(value),
        ($0.AckResponse value) => value.writeToBuffer()));
    $addMethod(
        $grpc.ServiceMethod<$0.MissionPromptResponse, $0.MissionPromptAck>(
            'RespondToMissionPrompt',
            respondToMissionPrompt_Pre,
            false,
            false,
            ($core.List<$core.int> value) =>
                $0.MissionPromptResponse.fromBuffer(value),
            ($0.MissionPromptAck value) => value.writeToBuffer()));
    $addMethod($grpc.ServiceMethod<$0.ListConnectedDevicesRequest,
            $0.ListConnectedDevicesResponse>(
        'ListConnectedDevices',
        listConnectedDevices_Pre,
        false,
        false,
        ($core.List<$core.int> value) =>
            $0.ListConnectedDevicesRequest.fromBuffer(value),
        ($0.ListConnectedDevicesResponse value) => value.writeToBuffer()));
    $addMethod($grpc.ServiceMethod<$0.RegisterDeviceRequest,
            $0.RegisterDeviceResponse>(
        'RegisterDevice',
        registerDevice_Pre,
        false,
        false,
        ($core.List<$core.int> value) =>
            $0.RegisterDeviceRequest.fromBuffer(value),
        ($0.RegisterDeviceResponse value) => value.writeToBuffer()));
    $addMethod($grpc.ServiceMethod<$0.UnregisterDeviceRequest,
            $0.UnregisterDeviceResponse>(
        'UnregisterDevice',
        unregisterDevice_Pre,
        false,
        false,
        ($core.List<$core.int> value) =>
            $0.UnregisterDeviceRequest.fromBuffer(value),
        ($0.UnregisterDeviceResponse value) => value.writeToBuffer()));
  }

  $async.Stream<$0.CoreMessage> executeTask(
      $grpc.ServiceCall call, $async.Stream<$0.DesktopMessage> request);

  $async.Future<$0.HealthCheckResponse> healthCheck_Pre($grpc.ServiceCall $call,
      $async.Future<$0.HealthCheckRequest> $request) async {
    return healthCheck($call, await $request);
  }

  $async.Future<$0.HealthCheckResponse> healthCheck(
      $grpc.ServiceCall call, $0.HealthCheckRequest request);

  $async.Stream<$0.Notification> subscribeNotifications_Pre(
      $grpc.ServiceCall $call,
      $async.Future<$0.SubscribeRequest> $request) async* {
    yield* subscribeNotifications($call, await $request);
  }

  $async.Stream<$0.Notification> subscribeNotifications(
      $grpc.ServiceCall call, $0.SubscribeRequest request);

  $async.Future<$0.AckResponse> ackNotification_Pre(
      $grpc.ServiceCall $call, $async.Future<$0.AckRequest> $request) async {
    return ackNotification($call, await $request);
  }

  $async.Future<$0.AckResponse> ackNotification(
      $grpc.ServiceCall call, $0.AckRequest request);

  $async.Future<$0.MissionPromptAck> respondToMissionPrompt_Pre(
      $grpc.ServiceCall $call,
      $async.Future<$0.MissionPromptResponse> $request) async {
    return respondToMissionPrompt($call, await $request);
  }

  $async.Future<$0.MissionPromptAck> respondToMissionPrompt(
      $grpc.ServiceCall call, $0.MissionPromptResponse request);

  $async.Future<$0.ListConnectedDevicesResponse> listConnectedDevices_Pre(
      $grpc.ServiceCall $call,
      $async.Future<$0.ListConnectedDevicesRequest> $request) async {
    return listConnectedDevices($call, await $request);
  }

  $async.Future<$0.ListConnectedDevicesResponse> listConnectedDevices(
      $grpc.ServiceCall call, $0.ListConnectedDevicesRequest request);

  $async.Future<$0.RegisterDeviceResponse> registerDevice_Pre(
      $grpc.ServiceCall $call,
      $async.Future<$0.RegisterDeviceRequest> $request) async {
    return registerDevice($call, await $request);
  }

  $async.Future<$0.RegisterDeviceResponse> registerDevice(
      $grpc.ServiceCall call, $0.RegisterDeviceRequest request);

  $async.Future<$0.UnregisterDeviceResponse> unregisterDevice_Pre(
      $grpc.ServiceCall $call,
      $async.Future<$0.UnregisterDeviceRequest> $request) async {
    return unregisterDevice($call, await $request);
  }

  $async.Future<$0.UnregisterDeviceResponse> unregisterDevice(
      $grpc.ServiceCall call, $0.UnregisterDeviceRequest request);
}
