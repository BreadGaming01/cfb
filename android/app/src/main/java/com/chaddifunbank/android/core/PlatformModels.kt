package com.chaddifunbank.android.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

@Serializable
data class StockDto(
    val id: Int = 0, val name: String = "", val symbol: String = "", val description: String = "",
    @SerialName("owner_id") val ownerId: Int = 0, val owner: String? = null,
    @SerialName("total_shares") val totalShares: Int = 0, val price: Double = 0.0,
    @SerialName("market_cap") val marketCap: Double = 0.0,
    @SerialName("owner_shares") val ownerShares: Int = 0,
    @SerialName("public_float") val publicFloat: Int = 0,
    @SerialName("change_pct") val changePct: Double = 0.0,
    val sparkline: List<Double> = emptyList(),
    @SerialName("my_shares") val myShares: Int = 0,
)

@Serializable
data class StockHolderDto(@SerialName("user_id") val userId: Int = 0, val username: String = "",
                          val shares: Int = 0, val pct: Double = 0.0)

@Serializable
data class StockOrderDto(val id: Int = 0, @SerialName("company_id") val companyId: Int = 0,
                         val company: String = "", val symbol: String = "", val shares: Int = 0,
                         @SerialName("price_per_share") val pricePerShare: Double = 0.0,
                         val seller: String? = null, @SerialName("is_active") val isActive: Boolean = true)

@Serializable
data class StockJobDto(val id: Int = 0, val title: String = "", val description: String = "",
                       val positions: Int = 0, @SerialName("salary_min") val salaryMin: Double = 0.0,
                       @SerialName("salary_max") val salaryMax: Double = 0.0,
                       @SerialName("is_active") val isActive: Boolean = true)

@Serializable
data class StockCompanyDto(
    val id: Int = 0, val name: String = "", val symbol: String = "", val description: String = "",
    @SerialName("owner_id") val ownerId: Int = 0, val owner: String? = null,
    @SerialName("total_shares") val totalShares: Int = 0, val price: Double = 0.0,
    @SerialName("market_cap") val marketCap: Double = 0.0,
    @SerialName("owner_shares") val ownerShares: Int = 0,
    @SerialName("public_float") val publicFloat: Int = 0,
    @SerialName("change_pct") val changePct: Double = 0.0,
    val sparkline: List<Double> = emptyList(), @SerialName("my_shares") val myShares: Int = 0,
    val holders: List<StockHolderDto> = emptyList(),
    val orders: List<StockOrderDto> = emptyList(),
    val jobs: List<StockJobDto> = emptyList(),
    @SerialName("is_owner") val isOwner: Boolean = false,
)

@Serializable
data class StockHoldingDto(val company: StockDto = StockDto(), val shares: Int = 0,
                           @SerialName("avg_buy_price") val avgBuyPrice: Double = 0.0,
                           @SerialName("current_value") val currentValue: Double = 0.0,
                           val invested: Double = 0.0, val pnl: Double = 0.0,
                           @SerialName("pnl_pct") val pnlPct: Double = 0.0)

@Serializable
data class StockPortfolioDto(val holdings: List<StockHoldingDto> = emptyList(),
                             val orders: List<StockOrderDto> = emptyList(),
                             @SerialName("total_value") val totalValue: Double = 0.0,
                             @SerialName("total_invested") val totalInvested: Double = 0.0,
                             @SerialName("total_pnl") val totalPnl: Double = 0.0)

@Serializable
data class CourseContentDto(val id: Int = 0, val type: String = "", val title: String = "",
                            val url: String? = null)

@Serializable
data class CourseDto(val id: Int = 0, val name: String = "", val description: String = "",
                     @SerialName("creator_id") val creatorId: Int = 0, val creator: String? = null,
                     val price: Double = 0.0, @SerialName("thumbnail_url") val thumbnailUrl: String? = null,
                     @SerialName("enrollment_count") val enrollmentCount: Int = 0,
                     val enrolled: Boolean = false, val content: List<CourseContentDto> = emptyList())

@Serializable
data class EnrolledCourseDto(@SerialName("enrollment_id") val enrollmentId: Int = 0,
                             val paid: Boolean = false, @SerialName("enrolled_at") val enrolledAt: String? = null,
                             val course: CourseDto = CourseDto())

@Serializable
data class CoursesMyDto(val created: List<CourseDto> = emptyList(),
                        val enrolled: List<EnrolledCourseDto> = emptyList())

@Serializable
data class ShowtimeDto(val id: Int = 0, @SerialName("starts_at") val startsAt: String = "",
                       val screen: String = "", val price: Double = 0.0, val rows: Int = 0, val cols: Int = 0)

@Serializable
data class MovieDto(val id: Int = 0, val title: String = "", val description: String = "",
                    @SerialName("duration_minutes") val durationMinutes: Int = 0, val rating: String = "PG",
                    @SerialName("poster_url") val posterUrl: String? = null,
                    val showtimes: List<ShowtimeDto> = emptyList())

@Serializable
data class MovieSeatDto(val id: Int = 0, @SerialName("showtime_id") val showtimeId: Int = 0,
                        @SerialName("seat_label") val seatLabel: String = "", val status: String = "available",
                        @SerialName("booking_id") val bookingId: Int? = null)

@Serializable
data class MovieAccessoryDto(val id: Int = 0, val name: String = "", val price: Double = 0.0,
                             val category: String = "")

@Serializable
data class MovieShowtimeDto(val movie: MovieDto = MovieDto(), val showtime: ShowtimeDto = ShowtimeDto(),
                            val seats: List<MovieSeatDto> = emptyList(),
                            val accessories: List<MovieAccessoryDto> = emptyList())

@Serializable
data class MovieBookingDto(val id: Int = 0, val code: String = "", @SerialName("user_id") val userId: Int = 0,
                           @SerialName("showtime_id") val showtimeId: Int = 0, val movie: String? = null,
                           @SerialName("starts_at") val startsAt: String? = null, val screen: String? = null,
                           val seats: List<String> = emptyList(), val accessories: List<JsonObject> = emptyList(),
                           val subtotal: Double = 0.0, val total: Double = 0.0, val status: String = "",
                           @SerialName("created_at") val createdAt: String? = null,
                           @SerialName("qr_token") val qrToken: String? = null)

@Serializable
data class GameDto(val id: String = "", val name: String = "", val description: String = "", val kind: String = "bet")

@Serializable
data class JobDto(val id: Int = 0, @SerialName("company_id") val companyId: Int = 0,
                  val company: String = "", val symbol: String = "", val title: String = "",
                  val description: String = "", val positions: Int = 0,
                  @SerialName("salary_min") val salaryMin: Double = 0.0,
                  @SerialName("salary_max") val salaryMax: Double = 0.0,
                  @SerialName("is_active") val isActive: Boolean = true,
                  @SerialName("created_at") val createdAt: String? = null)

@Serializable
data class JobApplicationDto(val id: Int = 0, @SerialName("job_id") val jobId: Int = 0,
                             @SerialName("company_id") val companyId: Int = 0,
                             val company: String = "", @SerialName("job_title") val jobTitle: String = "",
                             @SerialName("applicant_id") val applicantId: Int = 0, val applicant: String = "",
                             val position: String = "", val skills: String = "",
                             val qualifications: String = "", val experience: String = "",
                             val message: String = "", val status: String = "",
                             @SerialName("created_at") val createdAt: String? = null,
                             @SerialName("admin_notes") val adminNotes: String? = null)

@Serializable
data class EmploymentContractDto(val id: Int = 0, @SerialName("company_id") val companyId: Int = 0,
                                 val company: String = "", @SerialName("employee_id") val employeeId: Int = 0,
                                 val employee: String = "", val position: String = "",
                                 @SerialName("salary_amount") val salaryAmount: Double = 0.0,
                                 @SerialName("interval_days") val intervalDays: Int = 0,
                                 val status: String = "", @SerialName("start_at") val startAt: String? = null,
                                 @SerialName("next_payment_at") val nextPaymentAt: String? = null,
                                 @SerialName("last_payment_at") val lastPaymentAt: String? = null)

@Serializable
data class EmploymentDataDto(val contracts: List<EmploymentContractDto> = emptyList(),
                             val payments: List<JsonObject> = emptyList())

@Serializable
data class EmploymentCompanyDto(val company: StockDto = StockDto(),
                                val jobs: List<JobDto> = emptyList(),
                                val applications: List<JobApplicationDto> = emptyList(),
                                val contracts: List<EmploymentContractDto> = emptyList())

@Serializable
data class CartItemDto(val id: Int = 0, val type: String = "", @SerialName("item_id") val itemId: Int = 0,
                       val quantity: Int = 0, @SerialName("voucher_amount") val voucherAmount: Double? = null,
                       val name: String = "", val price: Double = 0.0,
                       @SerialName("image_url") val imageUrl: String? = null, val seller: String? = null,
                       val total: Double = 0.0)

@Serializable
data class CartDto(val items: List<CartItemDto> = emptyList(), val subtotal: Double = 0.0,
                   @SerialName("shopping_charge") val shoppingCharge: Double = 0.0, val total: Double = 0.0)

@Serializable
data class OrderDto(val id: Int = 0, @SerialName("product_id") val productId: Int = 0,
                    val amount: Double = 0.0, val quantity: Int = 0, val status: String = "",
                    @SerialName("order_date") val orderDate: String? = null)

@Serializable
data class IdentityCardDto(val id: Int = 0, @SerialName("user_id") val userId: Int = 0,
                           @SerialName("card_number") val cardNumber: String = "",
                           @SerialName("verification_token") val verificationToken: String = "",
                           val status: String = "", @SerialName("issued_at") val issuedAt: String = "",
                           @SerialName("expires_at") val expiresAt: String = "",
                           val department: String = "", val designation: String = "", val version: Int = 0,
                           @SerialName("full_name") val fullName: String = "", val username: String = "",
                           @SerialName("photo_url") val photoUrl: String? = null,
                           @SerialName("verify_url") val verifyUrl: String? = null,
                           @SerialName("pdf_url") val pdfUrl: String? = null)

@Serializable
data class IdentityDataDto(val card: IdentityCardDto = IdentityCardDto(), val action: String = "")

@Serializable
data class CardQrSourceDto(val type: String = "", @SerialName("card_number") val cardNumber: String = "",
                           @SerialName("holder_name") val holderName: String = "", val username: String = "",
                           @SerialName("is_own") val isOwn: Boolean = false, val token: String = "")

@Serializable
data class CardQrSourceEnvelope(val card: CardQrSourceDto = CardQrSourceDto())

@Serializable
data class MerchantPaymentDto(val id: Int = 0, val txn: String = "", val amount: Double = 0.0,
                              val status: String = "", @SerialName("session_key") val sessionKey: String = "",
                              @SerialName("payment_url") val paymentUrl: String? = null,
                              @SerialName("guest_payment_url") val guestPaymentUrl: String? = null,
                              @SerialName("upi_id") val upiId: String? = null,
                              val description: String? = null,
                              @SerialName("final_url") val finalUrl: String? = null,
                              @SerialName("merchant_name") val merchantName: String? = null,
                              @SerialName("created_at") val createdAt: String? = null)

@Serializable
data class MerchantPaymentEnvelope(@SerialName("payment_request") val paymentRequest: MerchantPaymentDto = MerchantPaymentDto())

@Serializable
data class AdminCardDto(val type: String = "", val id: Int = 0,
                        @SerialName("card_number") val cardNumber: String = "", val holder: String? = null,
                        @SerialName("user_id") val userId: Int = 0, val status: String = "",
                        @SerialName("is_active") val isActive: Boolean = false, val balance: Double? = null,
                        @SerialName("credit_limit") val creditLimit: Double? = null)

@Serializable
data class AdminIdentityRowDto(val user: UserDto = UserDto(), val card: IdentityCardDto? = null)
