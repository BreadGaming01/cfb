package com.chaddifunbank.android.core

import kotlinx.serialization.json.JsonObject
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Streaming

interface ApiService {
    @GET("api/v1/health")
    suspend fun health(): Response<ApiEnvelope<HealthData>>

    @GET("api/v1/auth/csrf")
    suspend fun csrf(): Response<ApiEnvelope<CsrfData>>

    @POST("api/v1/auth/login")
    suspend fun login(@Body body: JsonObject): Response<ApiEnvelope<AuthData>>

    @POST("api/v1/auth/register")
    suspend fun register(@Body body: JsonObject): Response<ApiEnvelope<AuthData>>

    @GET("api/v1/auth/me")
    suspend fun me(): Response<ApiEnvelope<AuthData>>

    @POST("api/v1/auth/logout")
    suspend fun logout(): Response<ApiEnvelope<JsonObject>>

    @PATCH("api/v1/auth/profile")
    suspend fun updateProfile(@Body body: JsonObject): Response<ApiEnvelope<AuthData>>

    @POST("api/v1/auth/change-password")
    suspend fun changePassword(@Body body: JsonObject): Response<ApiEnvelope<AuthData>>

    @GET("api/v1/dashboard")
    suspend fun dashboard(): Response<ApiEnvelope<DashboardData>>

    @GET("api/v1/accounts")
    suspend fun accounts(): Response<ApiEnvelope<List<AccountDto>>>

    @GET("api/v1/accounts/{id}")
    suspend fun account(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/transactions")
    suspend fun transactions(
        @Query("page") page: Int = 1,
        @Query("per_page") perPage: Int = 50,
        @Query("type") type: String? = null,
        @Query("q") query: String? = null,
        @Query("start") start: String? = null,
        @Query("end") end: String? = null,
    ): Response<ApiEnvelope<List<TransactionDto>>>

    @GET("api/v1/transactions/{id}")
    suspend fun transaction(@Path("id") id: Int): Response<ApiEnvelope<TransactionDto>>

    @GET("api/v1/passbook")
    suspend fun passbook(
        @Query("page") page: Int = 1,
        @Query("per_page") perPage: Int = 50,
        @Query("start") start: String? = null,
        @Query("end") end: String? = null,
    ): Response<ApiEnvelope<JsonObject>>

    @Streaming
    @GET("api/v1/passbook/pdf")
    suspend fun downloadPassbook(
        @Query("start") start: String? = null,
        @Query("end") end: String? = null,
    ): Response<ResponseBody>

    @POST("api/v1/transfers")
    suspend fun transfer(
        @Body body: JsonObject,
        @Header("Idempotency-Key") idempotencyKey: String,
    ): Response<ApiEnvelope<TransferData>>

    @POST("api/v1/transfers/resolve-qr")
    suspend fun resolveTransferQr(@Body body: JsonObject): Response<ApiEnvelope<ResolveData>>

    @POST("api/v1/payments/resolve-qr")
    suspend fun resolvePaymentQr(@Body body: JsonObject): Response<ApiEnvelope<ResolveData>>

    @POST("api/v1/payments/qr")
    suspend fun payQr(
        @Body body: JsonObject,
        @Header("Idempotency-Key") idempotencyKey: String,
    ): Response<ApiEnvelope<PaymentData>>

    @GET("api/v1/cards")
    suspend fun cards(): Response<ApiEnvelope<List<CardDto>>>

    @GET("api/v1/cards/id/{id}")
    suspend fun cardById(
        @Path("id") id: Int,
        @Query("type") type: String? = null,
        @Query("include_pin") includePin: Int = 0,
    ): Response<ApiEnvelope<CardEnvelope>>

    @GET("api/v1/cards/{type}/{number}")
    suspend fun card(
        @Path("type") type: String,
        @Path("number") number: String,
        @Query("include_pin") includePin: Int = 0,
    ): Response<ApiEnvelope<CardEnvelope>>

    @GET("api/v1/cards/requests")
    suspend fun cardRequests(): Response<ApiEnvelope<List<CardRequestDto>>>

    @POST("api/v1/cards/request")
    suspend fun requestCard(@Body body: JsonObject): Response<ApiEnvelope<CardRequestEnvelope>>

    @POST("api/v1/cards/{type}/{number}/status")
    suspend fun cardStatus(
        @Path("type") type: String,
        @Path("number") number: String,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<CardEnvelope>>

    @POST("api/v1/cards/{type}/{number}/pin")
    suspend fun changeCardPin(
        @Path("type") type: String,
        @Path("number") number: String,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<MessageResponse>>

    @POST("api/v1/cards/{type}/{number}/load")
    suspend fun loadCard(
        @Path("type") type: String,
        @Path("number") number: String,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/cards/{type}/{number}/withdraw")
    suspend fun withdrawCard(
        @Path("type") type: String,
        @Path("number") number: String,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/cards/pay-credit")
    suspend fun payCredit(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/cards/transfer")
    suspend fun cardTransfer(
        @Body body: JsonObject,
        @Header("Idempotency-Key") idempotencyKey: String,
    ): Response<ApiEnvelope<JsonObject>>

    @Streaming
    @GET("api/v1/cards/{type}/{number}/pdf")
    suspend fun downloadCardPdf(
        @Path("type") type: String,
        @Path("number") number: String,
        @Query("include_pin") includePin: Int = 0,
    ): Response<ResponseBody>

    @GET("api/v1/notices")
    suspend fun notices(): Response<ApiEnvelope<List<NoticeDto>>>

    @POST("api/v1/notices/{id}/read")
    suspend fun markNoticeRead(@Path("id") id: Int): Response<ApiEnvelope<NoticeEnvelope>>

    @GET("api/v1/messages/conversations")
    suspend fun conversations(): Response<ApiEnvelope<List<ConversationDto>>>

    @GET("api/v1/messages/{userId}")
    suspend fun messages(@Path("userId") userId: Int): Response<ApiEnvelope<MessagesData>>

    @POST("api/v1/messages/{userId}")
    suspend fun sendMessage(
        @Path("userId") userId: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<MessageEnvelope>>

    @GET("api/v1/reports")
    suspend fun reports(): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/reports")
    suspend fun createReport(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/leaderboard")
    suspend fun leaderboard(): Response<ApiEnvelope<List<JsonObject>>>

    @GET("api/v1/developer/overview")
    suspend fun developerOverview(): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/developer/tokens")
    suspend fun tokens(): Response<ApiEnvelope<List<DeveloperTokenDto>>>

    @POST("api/v1/developer/tokens")
    suspend fun createToken(@Body body: JsonObject): Response<ApiEnvelope<DeveloperTokenEnvelope>>

    @DELETE("api/v1/developer/tokens/{id}")
    suspend fun revokeToken(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/developer/tokens/{id}/regenerate")
    suspend fun regenerateToken(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/developer/tokens/{id}/webhook")
    suspend fun configureDeveloperWebhook(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/developer/payments")
    suspend fun developerPayments(): Response<ApiEnvelope<List<PaymentRequestDto>>>

    @POST("api/v1/developer/payments/{txn}/cancel")
    suspend fun cancelDeveloperPayment(@Path("txn") txn: String): Response<ApiEnvelope<JsonObject>>

    @POST("api/pay/refund")
    suspend fun refundDeveloperPayment(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/admin/summary")
    suspend fun adminSummary(): Response<ApiEnvelope<AdminSummaryDto>>

    @GET("api/v1/admin/users")
    suspend fun adminUsers(
        @Query("q") query: String? = null,
        @Query("page") page: Int = 1,
        @Query("per_page") perPage: Int = 50,
    ): Response<ApiEnvelope<List<UserDto>>>

    @GET("api/v1/admin/users/{id}")
    suspend fun adminUser(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @PATCH("api/v1/admin/users/{id}")
    suspend fun adminUpdateUser(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<AdminUserEnvelope>>

    @DELETE("api/v1/admin/users/{id}")
    suspend fun adminDeleteUser(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/admin/users/{id}/freeze")
    suspend fun adminFreeze(@Path("id") id: Int): Response<ApiEnvelope<AdminUserEnvelope>>

    @POST("api/v1/admin/users/{id}/deposit")
    suspend fun adminDeposit(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<AdminUserEnvelope>>

    @POST("api/v1/admin/users/{id}/withdraw")
    suspend fun adminWithdraw(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<AdminUserEnvelope>>

    @POST("api/v1/admin/users/{id}/notice")
    suspend fun adminNotice(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<NoticeEnvelope>>

    @POST("api/v1/admin/reset")
    suspend fun adminReset(@Body body: JsonObject): Response<ApiEnvelope<ResetResponse>>

    @GET("api/v1/admin/audit")
    suspend fun adminAudit(): Response<ApiEnvelope<List<JsonObject>>>

    @GET("api/v1/admin/hidden-money")
    suspend fun hiddenMoney(): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/admin/hidden-money")
    suspend fun creditHiddenMoney(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/products")
    suspend fun products(): Response<ApiEnvelope<List<ProductDto>>>

    @POST("api/v1/products/{id}/buy")
    suspend fun buyProduct(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/tickets")
    suspend fun tickets(): Response<ApiEnvelope<List<TicketDto>>>

    @POST("api/v1/tickets/{id}/buy")
    suspend fun buyTicket(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/vouchers/my")
    suspend fun vouchers(): Response<ApiEnvelope<List<VoucherDto>>>

    @POST("api/v1/vouchers/create")
    suspend fun createVoucher(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/vouchers/redeem")
    suspend fun redeemVoucher(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/loans")
    suspend fun loans(): Response<ApiEnvelope<LoansData>>

    @POST("api/v1/loans/apply")
    suspend fun applyLoan(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/loans/{id}/pay")
    suspend fun payLoan(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/savings/piggy-banks")
    suspend fun piggyBanks(): Response<ApiEnvelope<List<PiggyBankDto>>>

    @POST("api/v1/savings/piggy-banks")
    suspend fun createPiggyBank(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/savings/piggy-banks/{id}/add")
    suspend fun addToPiggyBank(
        @Path("id") id: Int,
        @Body body: JsonObject,
    ): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/autopay")
    suspend fun autopay(): Response<ApiEnvelope<List<AutopayDto>>>

    @POST("api/v1/autopay/{id}/{action}")
    suspend fun autopayAction(
        @Path("id") id: Int,
        @Path("action") action: String,
    ): Response<ApiEnvelope<JsonObject>>
}
