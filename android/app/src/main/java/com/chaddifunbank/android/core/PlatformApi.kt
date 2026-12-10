package com.chaddifunbank.android.core

import kotlinx.serialization.json.JsonObject
import okhttp3.MultipartBody
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.PATCH
import retrofit2.http.Multipart
import retrofit2.http.POST
import retrofit2.http.Part
import retrofit2.http.Path
import retrofit2.http.Query
import retrofit2.http.Streaming

interface PlatformApi {
    @Multipart @POST("api/v1/auth/photo")
    suspend fun uploadProfilePhoto(@Part photo: MultipartBody.Part): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/stocks") suspend fun stocks(): Response<ApiEnvelope<List<StockDto>>>
    @GET("api/v1/stocks/portfolio") suspend fun stockPortfolio(): Response<ApiEnvelope<StockPortfolioDto>>
    @GET("api/v1/stocks/company/{id}") suspend fun stockCompany(@Path("id") id: Int): Response<ApiEnvelope<StockCompanyDto>>
    @POST("api/v1/stocks/company") suspend fun createCompany(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/stocks/company/{id}/buy") suspend fun buyStock(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/stocks/company/{id}/sell") suspend fun sellStock(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/stocks/company/{id}/list") suspend fun listStock(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/stocks/orders/{id}/buy") suspend fun buyStockOrder(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/stocks/orders/{id}/cancel") suspend fun cancelStockOrder(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/courses") suspend fun courses(): Response<ApiEnvelope<List<CourseDto>>>
    @GET("api/v1/courses/my") suspend fun myCourses(): Response<ApiEnvelope<CoursesMyDto>>
    @GET("api/v1/courses/{id}") suspend fun course(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/courses") suspend fun createCourse(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/courses/{id}/enroll") suspend fun enrollCourse(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/courses/{id}/checkout") suspend fun checkoutCourse(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/movies") suspend fun movies(): Response<ApiEnvelope<List<MovieDto>>>
    @GET("api/v1/movies/{id}") suspend fun movie(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/movies/showtimes/{id}") suspend fun movieShowtime(@Path("id") id: Int): Response<ApiEnvelope<MovieShowtimeDto>>
    @POST("api/v1/movies/showtimes/{id}/book") suspend fun bookMovie(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/movies/bookings") suspend fun movieBookings(): Response<ApiEnvelope<List<MovieBookingDto>>>
    @POST("api/v1/movies/bookings/{id}/cancel") suspend fun cancelMovieBooking(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/games") suspend fun games(): Response<ApiEnvelope<List<GameDto>>>
    @GET("api/v1/games/profile") suspend fun gameProfile(): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/games/history") suspend fun gameHistory(@Query("limit") limit: Int = 50): Response<ApiEnvelope<List<JsonObject>>>
    @GET("api/v1/games/leaderboard") suspend fun gameLeaderboard(@Query("game_id") gameId: String? = null): Response<ApiEnvelope<List<JsonObject>>>
    @POST("api/v1/games/{id}/score") suspend fun submitGameScore(
        @Path("id") id: String,
        @Body body: JsonObject,
        @Header("Idempotency-Key") idempotencyKey: String,
        @Header("X-Client") client: String = "android",
    ): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/games/{id}/play") suspend fun playGame(@Path("id") id: String, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/games/{id}/complete") suspend fun completeGame(@Path("id") id: String, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/games/spin-wheel/spin") suspend fun spinWheel(): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/games/trivia") suspend fun trivia(): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/games/trivia/award") suspend fun awardTrivia(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/games/state/{type}") suspend fun gameState(@Path("type") type: String): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/games/state/{type}") suspend fun saveGameState(@Path("type") type: String, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/employment/jobs") suspend fun jobs(): Response<ApiEnvelope<List<JobDto>>>
    @POST("api/v1/employment/jobs/{id}/apply") suspend fun applyJob(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/employment/applications") suspend fun applications(): Response<ApiEnvelope<List<JobApplicationDto>>>
    @GET("api/v1/employment") suspend fun employment(): Response<ApiEnvelope<EmploymentDataDto>>
    @GET("api/v1/employment/company/{id}") suspend fun companyEmployment(@Path("id") id: Int): Response<ApiEnvelope<EmploymentCompanyDto>>
    @POST("api/v1/employment/company/{id}/jobs") suspend fun createJob(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/employment/applications/{id}/{action}") suspend fun applicationAction(@Path("id") id: Int, @Path("action") action: String, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/employment/contracts/{id}/{action}") suspend fun contractAction(@Path("id") id: Int, @Path("action") action: String): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/employment/payroll/process") suspend fun processPayroll(): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/cart") suspend fun cart(): Response<ApiEnvelope<CartDto>>
    @POST("api/v1/cart/add") suspend fun addToCart(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @PATCH("api/v1/cart/items/{id}") suspend fun updateCartItem(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @DELETE("api/v1/cart/items/{id}") suspend fun removeCartItem(@Path("id") id: Int): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/cart/checkout") suspend fun checkoutCart(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/orders") suspend fun orders(): Response<ApiEnvelope<List<OrderDto>>>

    @GET("api/v1/identity") suspend fun identity(): Response<ApiEnvelope<IdentityDataDto>>
    @POST("api/v1/identity/refresh") suspend fun refreshIdentity(): Response<ApiEnvelope<IdentityDataDto>>
    @Streaming @GET("identity/card.pdf") suspend fun downloadIdentityPdf(): Response<ResponseBody>
    @POST("api/v1/cards/resolve-source") suspend fun resolveCardSource(@Body body: JsonObject): Response<ApiEnvelope<CardQrSourceEnvelope>>
    @GET("api/v1/cards/{type}/{number}/qr.png") suspend fun cardQr(@Path("type") type: String, @Path("number") number: String): Response<ApiEnvelope<JsonObject>>

    @POST("api/v1/developer/payment-requests") suspend fun createPaymentRequest(@Body body: JsonObject): Response<ApiEnvelope<MerchantPaymentEnvelope>>
    @GET("api/v1/developer/payment-requests/verify") suspend fun verifyPaymentRequest(@Query("token") token: String, @Query("txn") txn: String): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/developer/payment-requests/{txn}/pay") suspend fun payPaymentRequest(@Path("txn") txn: String, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/developer/docs") suspend fun developerDocs(): Response<ApiEnvelope<JsonObject>>

    @GET("api/v1/admin/cards") suspend fun adminCards(): Response<ApiEnvelope<List<AdminCardDto>>>
    @GET("api/v1/admin/payroll") suspend fun adminPayroll(): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/admin/identity") suspend fun adminIdentity(): Response<ApiEnvelope<List<AdminIdentityRowDto>>>
    @POST("api/v1/admin/identity/{id}/generate") suspend fun adminGenerateIdentity(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/admin/identity/{id}/status") suspend fun adminIdentityStatus(@Path("id") id: Int, @Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @GET("api/v1/admin/bulk/summary") suspend fun adminBulkSummary(): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/admin/bulk/accounts") suspend fun adminBulkAccounts(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
    @POST("api/v1/admin/bulk/cards") suspend fun adminBulkCards(@Body body: JsonObject): Response<ApiEnvelope<JsonObject>>
}
