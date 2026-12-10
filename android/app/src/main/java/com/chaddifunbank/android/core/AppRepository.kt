package com.chaddifunbank.android.core

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.ResponseBody
import retrofit2.Response
import java.io.File
import java.io.FileOutputStream
import java.util.UUID

class AppRepository(context: Context) {
    private val appContext = context.applicationContext
    val settings = SettingsStore(appContext)
    val api = ApiClient(appContext)

    suspend fun saveServer(rawUrl: String): HealthData = withContext(Dispatchers.IO) {
        val normalized = ServerUrl.normalize(rawUrl)
            ?: throw ApiException("Enter a valid server address", "invalid_url")
        val health = api.validateServer(normalized)
        settings.saveServerUrl(normalized)
        api.configure(normalized)
        health
    }

    suspend fun checkServer(rawUrl: String): HealthData = withContext(Dispatchers.IO) {
        api.validateServer(rawUrl)
    }

    suspend fun bootstrap(): UserDto? = withContext(Dispatchers.IO) {
        try {
            val response = api.service().me()
            val body = response.body()
            if (response.isSuccessful && body?.success == true) {
                body.data?.csrfToken?.let { api.csrfToken = it }
                body.data?.user
            } else {
                if (response.code() == 401) api.clearSession()
                null
            }
        } catch (_: Exception) {
            null
        }
    }

    suspend fun login(email: String, password: String): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        val response = api.service().login(buildJsonObject {
            put("email", email.trim())
            put("password", password)
        })
        val data = unwrap(response)
        api.csrfToken = data.csrfToken
        data.user
    }

    suspend fun register(
        username: String,
        email: String,
        password: String,
        confirmPassword: String,
        dob: String? = null,
    ): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        val response = api.service().register(buildJsonObject {
            put("username", username.trim())
            put("email", email.trim())
            put("password", password)
            put("confirm_password", confirmPassword)
            if (!dob.isNullOrBlank()) put("dob", dob)
        })
        unwrap(response).user
    }

    suspend fun logout() = withContext(Dispatchers.IO) {
        try {
            api.ensureCsrf()
            api.service().logout()
        } catch (_: Exception) {
        } finally {
            api.clearSession()
        }
    }

    suspend fun dashboard(): DashboardData = withContext(Dispatchers.IO) {
        unwrap(api.service().dashboard())
    }

    suspend fun accounts(): List<AccountDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().accounts())
    }

    suspend fun transactions(
        page: Int = 1,
        type: String? = null,
        query: String? = null,
        start: String? = null,
        end: String? = null,
    ): Pair<List<TransactionDto>, Meta?> = withContext(Dispatchers.IO) {
        val response = api.service().transactions(page, 50, type, query, start, end)
        val body = response.body()
        if (!response.isSuccessful || body?.success != true) {
            throw ApiException(body?.error?.message ?: response.errorMessage(),
                body?.error?.code ?: "error", response.code())
        }
        (body.data ?: emptyList()) to body.meta
    }

    suspend fun cards(): List<CardDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().cards())
    }

    suspend fun card(type: String, number: String, includePin: Boolean = false): CardDto =
        withContext(Dispatchers.IO) {
            unwrap(api.service().card(type, number, if (includePin) 1 else 0)).card
        }

    suspend fun cardById(id: Int, type: String? = null, includePin: Boolean = false): CardDto =
        withContext(Dispatchers.IO) {
            unwrap(api.service().cardById(id, type, if (includePin) 1 else 0)).card
        }

    suspend fun requestCard(
        cardType: String,
        pin: String,
        initialBalance: Double = 0.0,
        creditLimit: Double = 0.0,
        dailyLimit: Double = 50_000.0,
        perTransactionLimit: Double = 25_000.0,
    ): CardRequestDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().requestCard(buildJsonObject {
            put("card_type", cardType)
            put("pin", pin)
            put("initial_balance", initialBalance)
            put("credit_limit", creditLimit)
            put("daily_limit", dailyLimit)
            put("per_transaction_limit", perTransactionLimit)
        })).request
    }

    suspend fun cardAction(type: String, number: String, action: String): CardDto =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().cardStatus(type, number, buildJsonObject {
                put("action", action)
            })).card
        }

    suspend fun changeCardPin(type: String, number: String, currentPin: String, newPin: String) =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().changeCardPin(type, number, buildJsonObject {
                put("current_pin", currentPin)
                put("new_pin", newPin)
            }))
        }

    suspend fun loadPrepaid(number: String, amount: Double) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().loadCard("prepaid", number, buildJsonObject { put("amount", amount) }))
    }

    suspend fun withdrawPrepaid(number: String, amount: Double) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().withdrawCard("prepaid", number, buildJsonObject { put("amount", amount) }))
    }

    suspend fun payCredit(number: String, amount: Double) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().payCredit(buildJsonObject {
            put("card_number", number)
            put("amount", amount)
        }))
    }

    suspend fun cardTransfer(sender: String, receiver: String, pin: String, amount: Double) =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().cardTransfer(buildJsonObject {
                put("sender_card", sender)
                put("receiver_card", receiver)
                put("pin", pin)
                put("amount", amount)
            }, UUID.randomUUID().toString()))
        }

    suspend fun transfer(
        recipientType: String,
        recipient: String,
        amount: Double,
        description: String,
    ): TransferData = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().transfer(buildJsonObject {
            put("recipient_type", recipientType)
            put("recipient", recipient)
            put("amount", amount)
            put("description", description)
        }, UUID.randomUUID().toString()))
    }

    suspend fun resolveQr(qr: String, payment: Boolean = false): RecipientDto =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            val body = buildJsonObject { put("qr_data", qr) }
            if (payment) {
                unwrap(api.service().resolvePaymentQr(body)).recipient
            } else {
                unwrap(api.service().resolveTransferQr(body)).recipient
            }
        }

    suspend fun payQr(
        qr: String,
        amount: Double,
        sourceType: String,
        cardNumber: String? = null,
        pin: String? = null,
        purpose: String = "QR payment",
    ): PaymentData = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().payQr(buildJsonObject {
            put("qr_data", qr)
            put("amount", amount)
            put("source_type", sourceType)
            if (!cardNumber.isNullOrBlank()) put("card_number", cardNumber)
            if (!pin.isNullOrBlank()) put("pin", pin)
            put("purpose", purpose)
        }, UUID.randomUUID().toString()))
    }

    suspend fun notices(): List<NoticeDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().notices())
    }

    suspend fun markNoticeRead(id: Int) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().markNoticeRead(id))
    }

    suspend fun conversations(): List<ConversationDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().conversations())
    }

    suspend fun messages(userId: Int): MessagesData = withContext(Dispatchers.IO) {
        unwrap(api.service().messages(userId))
    }

    suspend fun sendMessage(userId: Int, content: String) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().sendMessage(userId, buildJsonObject { put("content", content) }))
    }

    suspend fun updateProfile(
        username: String,
        email: String,
        phone: String,
        address: String,
    ): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().updateProfile(buildJsonObject {
            put("username", username)
            put("email", email)
            put("phone", phone)
            put("address", address)
        })).user
    }

    suspend fun changePassword(current: String, new: String, confirm: String) =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            val data = unwrap(api.service().changePassword(buildJsonObject {
                put("current_password", current)
                put("new_password", new)
                put("confirm_password", confirm)
            }))
            if (data.csrfToken.isNotBlank()) api.csrfToken = data.csrfToken
            data
        }

    suspend fun adminSummary(): AdminSummaryDto = withContext(Dispatchers.IO) {
        unwrap(api.service().adminSummary())
    }

    suspend fun adminUsers(query: String = ""): List<UserDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().adminUsers(query.ifBlank { null }))
    }

    suspend fun adminFreeze(id: Int): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().adminFreeze(id)).user
    }

    suspend fun adminDeposit(id: Int, amount: Double): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().adminDeposit(id, buildJsonObject { put("amount", amount) })).user
    }

    suspend fun adminWithdraw(id: Int, amount: Double): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().adminWithdraw(id, buildJsonObject { put("amount", amount) })).user
    }

    suspend fun adminDeleteUser(id: Int) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().adminDeleteUser(id))
    }

    suspend fun adminNotice(id: Int, title: String, content: String) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().adminNotice(id, buildJsonObject {
            put("title", title)
            put("content", content)
        }))
    }

    suspend fun hiddenMoney(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(api.service().hiddenMoney())
    }

    suspend fun creditHiddenMoney(id: Int, amount: Double, reason: String): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().creditHiddenMoney(buildJsonObject {
                put("user_id", id)
                put("amount", amount)
                put("reason", reason)
            }))
        }

    suspend fun adminReset(password: String): ResetResponse = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().adminReset(buildJsonObject {
            put("confirmation", "RESET")
            put("password", password)
        }))
    }

    suspend fun tokens(): List<DeveloperTokenDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().tokens())
    }

    suspend fun createToken(label: String, merchant: String,
                            environment: String = "production",
                            appName: String = "", expiresDays: Int? = null): DeveloperTokenDto =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().createToken(buildJsonObject {
                put("label", label)
                put("merchant_name", merchant)
                put("environment", environment)
                put("app_name", appName)
                expiresDays?.let { put("expires_days", it) }
            })).token
        }

    suspend fun developerOverview(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(api.service().developerOverview())
    }

    suspend fun regenerateToken(id: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().regenerateToken(id))
    }

    suspend fun configureTokenWebhook(id: Int, webhookUrl: String,
                                      callbackUrl: String = ""): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().configureDeveloperWebhook(id, buildJsonObject {
                put("webhook_url", webhookUrl)
                put("callback_url", callbackUrl)
            }))
        }

    suspend fun cancelDeveloperPayment(txn: String): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().cancelDeveloperPayment(txn))
    }

    suspend fun refundDeveloperPayment(token: String, txn: String,
                                       amount: Double? = null): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().refundDeveloperPayment(buildJsonObject {
                put("token", token)
                put("txn", txn)
                amount?.let { put("amount", it) }
            }))
        }

    suspend fun revokeToken(id: Int) = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().revokeToken(id))
    }

    suspend fun developerPayments(): List<PaymentRequestDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().developerPayments())
    }

    suspend fun products(): List<ProductDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().products())
    }

    suspend fun buyProduct(id: Int, quantity: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().buyProduct(id, buildJsonObject { put("quantity", quantity) }))
    }

    suspend fun tickets(): List<TicketDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().tickets())
    }

    suspend fun buyTicket(id: Int, attendeeName: String): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().buyTicket(id, buildJsonObject {
            put("attendee_name", attendeeName)
        }))
    }

    suspend fun vouchers(): List<VoucherDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().vouchers())
    }

    suspend fun redeemVoucher(code: String): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().redeemVoucher(buildJsonObject { put("code", code) }))
    }

    suspend fun loans(): LoansData = withContext(Dispatchers.IO) {
        unwrap(api.service().loans())
    }

    suspend fun applyLoan(
        loanTypeId: Int,
        amount: Double,
        termMonths: Int,
        monthlyIncome: Double = 50_000.0,
        purpose: String = "Personal loan via the CFB Android app",
        employment: String = "employed",
    ): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().applyLoan(buildJsonObject {
            put("loan_type_id", loanTypeId)
            put("amount", amount)
            put("term_months", termMonths)
            put("monthly_income", monthlyIncome)
            put("purpose", purpose)
            put("employment_status", employment)
        }))
    }

    suspend fun createVoucher(amount: Double, days: Int = 30): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().createVoucher(buildJsonObject {
                put("amount", amount)
                put("expires_days", days)
            }))
        }

    suspend fun piggyBanks(): List<PiggyBankDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().piggyBanks())
    }

    suspend fun createPiggyBank(name: String, target: Double): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().createPiggyBank(buildJsonObject {
                put("name", name)
                put("target_amount", target)
            }))
        }

    suspend fun addToPiggyBank(id: Int, amount: Double): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(api.service().addToPiggyBank(id, buildJsonObject { put("amount", amount) }))
        }

    suspend fun autopay(): List<AutopayDto> = withContext(Dispatchers.IO) {
        unwrap(api.service().autopay())
    }

    suspend fun autopayAction(id: Int, action: String): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(api.service().autopayAction(id, action))
    }

    private fun platform() = api.platformService()

    suspend fun uploadProfilePhoto(file: File): UserDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        val body = okhttp3.RequestBody.create("image/*".toMediaTypeOrNull(), file)
        val part = okhttp3.MultipartBody.Part.createFormData("photo", file.name, body)
        unwrap(platform().uploadProfilePhoto(part)).get("user")?.let {
            api.json.decodeFromJsonElement(UserDto.serializer(), it)
        } ?: throw ApiException("Profile update failed", "profile_failed")
    }

    suspend fun stocks(): List<StockDto> = withContext(Dispatchers.IO) {
        unwrap(platform().stocks())
    }

    suspend fun stockPortfolio(): StockPortfolioDto = withContext(Dispatchers.IO) {
        unwrap(platform().stockPortfolio())
    }

    suspend fun stockCompany(id: Int): StockCompanyDto = withContext(Dispatchers.IO) {
        unwrap(platform().stockCompany(id))
    }

    suspend fun createCompany(name: String, symbol: String, description: String, shares: Int): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().createCompany(buildJsonObject {
                put("name", name); put("symbol", symbol); put("description", description)
                put("total_shares", shares)
            }))
        }

    suspend fun buyStock(id: Int, shares: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().buyStock(id, buildJsonObject { put("shares", shares) }))
    }

    suspend fun sellStock(id: Int, shares: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().sellStock(id, buildJsonObject { put("shares", shares) }))
    }

    suspend fun listStock(id: Int, shares: Int, price: Double): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().listStock(id, buildJsonObject {
            put("shares", shares); put("price_per_share", price)
        }))
    }

    suspend fun buyStockOrder(id: Int, shares: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().buyStockOrder(id, buildJsonObject { put("shares", shares) }))
    }

    suspend fun cancelStockOrder(id: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().cancelStockOrder(id))
    }

    suspend fun courses(): List<CourseDto> = withContext(Dispatchers.IO) {
        unwrap(platform().courses())
    }

    suspend fun myCourses(): CoursesMyDto = withContext(Dispatchers.IO) {
        unwrap(platform().myCourses())
    }

    suspend fun createCourse(name: String, description: String, price: Double): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().createCourse(buildJsonObject {
                put("name", name); put("description", description); put("price", price)
            }))
        }

    suspend fun enrollCourse(id: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().enrollCourse(id))
    }

    suspend fun checkoutCourse(id: Int, sourceType: String, cardNumber: String = "",
                               cardPin: String = ""): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().checkoutCourse(id, buildJsonObject {
            put("source_type", sourceType)
            if (cardNumber.isNotBlank()) put("card_number", cardNumber)
            if (cardPin.isNotBlank()) put("card_pin", cardPin)
        }))
    }

    suspend fun movies(): List<MovieDto> = withContext(Dispatchers.IO) {
        unwrap(platform().movies())
    }

    suspend fun movieShowtime(id: Int): MovieShowtimeDto = withContext(Dispatchers.IO) {
        unwrap(platform().movieShowtime(id))
    }

    suspend fun bookMovie(showtimeId: Int, seats: List<String>, accessories: Map<Int, Int>,
                          sourceType: String, cardNumber: String = "", cardPin: String = ""): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            val accessoryJson = buildJsonObject {
                accessories.filter { it.value > 0 }.forEach { (id, qty) -> put(id.toString(), qty) }
            }
            unwrap(platform().bookMovie(showtimeId, buildJsonObject {
                put("seats", kotlinx.serialization.json.JsonArray(seats.map {
                    kotlinx.serialization.json.JsonPrimitive(it)
                }))
                put("accessories", accessoryJson)
                put("source_type", sourceType)
                if (cardNumber.isNotBlank()) put("card_number", cardNumber)
                if (cardPin.isNotBlank()) put("card_pin", cardPin)
            }))
        }

    suspend fun movieBookings(): List<MovieBookingDto> = withContext(Dispatchers.IO) {
        unwrap(platform().movieBookings())
    }

    suspend fun cancelMovieBooking(id: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().cancelMovieBooking(id))
    }

    suspend fun games(): List<GameDto> = withContext(Dispatchers.IO) {
        unwrap(platform().games())
    }

    suspend fun gameProfile(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().gameProfile())
    }

    suspend fun gameHistory(limit: Int = 50): List<JsonObject> = withContext(Dispatchers.IO) {
        unwrap(platform().gameHistory(limit))
    }

    suspend fun gameLeaderboard(gameId: String? = null): List<JsonObject> =
        withContext(Dispatchers.IO) {
            unwrap(platform().gameLeaderboard(gameId))
        }

    suspend fun submitGameScore(gameId: String, score: Int, duration: Int): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().submitGameScore(gameId, buildJsonObject {
                put("score", score)
                put("duration", duration)
            }, UUID.randomUUID().toString()))
        }

    suspend fun playGame(id: String, body: JsonObject): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().playGame(id, body))
    }

    suspend fun completeGame(id: String, score: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().completeGame(id, buildJsonObject { put("score", score) }))
    }

    suspend fun spinWheel(): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().spinWheel())
    }

    suspend fun trivia(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().trivia())
    }

    suspend fun awardTrivia(token: String, answers: List<Int>): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().awardTrivia(buildJsonObject {
            put("token", token)
            put("answers", kotlinx.serialization.json.JsonArray(answers.map {
                kotlinx.serialization.json.JsonPrimitive(it)
            }))
        }))
    }

    suspend fun jobs(): List<JobDto> = withContext(Dispatchers.IO) {
        unwrap(platform().jobs())
    }

    suspend fun applyJob(id: Int, position: String, skills: String, qualifications: String,
                         experience: String, message: String): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().applyJob(id, buildJsonObject {
            put("position", position); put("skills", skills)
            put("qualifications", qualifications); put("experience", experience)
            put("message", message)
        }))
    }

    suspend fun applications(): List<JobApplicationDto> = withContext(Dispatchers.IO) {
        unwrap(platform().applications())
    }

    suspend fun employment(): EmploymentDataDto = withContext(Dispatchers.IO) {
        unwrap(platform().employment())
    }

    suspend fun companyEmployment(id: Int): EmploymentCompanyDto = withContext(Dispatchers.IO) {
        unwrap(platform().companyEmployment(id))
    }

    suspend fun createJob(companyId: Int, title: String, description: String, positions: Int,
                          salaryMin: Double, salaryMax: Double): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().createJob(companyId, buildJsonObject {
            put("title", title); put("description", description); put("positions", positions)
            put("salary_min", salaryMin); put("salary_max", salaryMax)
        }))
    }

    suspend fun applicationAction(id: Int, action: String, salary: Double = 0.0,
                                  intervalDays: Int = 7): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().applicationAction(id, action, buildJsonObject {
            if (action == "hire") { put("salary_amount", salary); put("interval_days", intervalDays) }
        }))
    }

    suspend fun contractAction(id: Int, action: String): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().contractAction(id, action))
    }

    suspend fun processPayroll(): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().processPayroll())
    }

    suspend fun cart(): CartDto = withContext(Dispatchers.IO) {
        unwrap(platform().cart())
    }

    suspend fun addToCart(productId: Int, quantity: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().addToCart(buildJsonObject {
            put("product_id", productId); put("quantity", quantity)
        }))
    }

    suspend fun updateCartItem(id: Int, quantity: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().updateCartItem(id, buildJsonObject { put("quantity", quantity) }))
    }

    suspend fun removeCartItem(id: Int): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().removeCartItem(id))
    }

    suspend fun checkoutCart(sourceType: String, cardNumber: String = "", cardPin: String = ""): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().checkoutCart(buildJsonObject {
                put("source_type", sourceType)
                if (cardNumber.isNotBlank()) put("card_number", cardNumber)
                if (cardPin.isNotBlank()) put("card_pin", cardPin)
            }))
        }

    suspend fun orders(): List<OrderDto> = withContext(Dispatchers.IO) {
        unwrap(platform().orders())
    }

    suspend fun identity(): IdentityDataDto = withContext(Dispatchers.IO) {
        unwrap(platform().identity())
    }

    suspend fun refreshIdentity(): IdentityDataDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().refreshIdentity())
    }

    suspend fun downloadIdentityPdf(): File = withContext(Dispatchers.IO) {
        val response = platform().downloadIdentityPdf()
        if (!response.isSuccessful) throw ApiException(response.errorMessage(), "download_failed", response.code())
        writeDocument(response.body() ?: throw ApiException("Empty PDF", "empty_pdf"),
            "identity-card-${System.currentTimeMillis()}.pdf")
    }

    suspend fun resolveCardSource(qr: String): CardQrSourceDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().resolveCardSource(buildJsonObject { put("qr_data", qr) })).card
    }

    suspend fun cardQr(type: String, number: String): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().cardQr(type, number))
    }

    suspend fun createPaymentRequest(token: String, amount: Double, finalUrl: String,
                                     sessionKey: String): MerchantPaymentDto = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().createPaymentRequest(buildJsonObject {
            put("token", token); put("amount", amount); put("final_url", finalUrl)
            put("session_key", sessionKey)
        })).paymentRequest
    }

    suspend fun verifyPaymentRequest(token: String, txn: String): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().verifyPaymentRequest(token, txn))
    }

    suspend fun payPaymentRequest(txn: String, sourceType: String, cardNumber: String = "",
                                  cardPin: String = ""): JsonObject = withContext(Dispatchers.IO) {
        api.ensureCsrf()
        unwrap(platform().payPaymentRequest(txn, buildJsonObject {
            put("source_type", sourceType)
            if (cardNumber.isNotBlank()) put("card_number", cardNumber)
            if (cardPin.isNotBlank()) put("card_pin", cardPin)
        }))
    }

    suspend fun developerDocs(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().developerDocs())
    }

    suspend fun adminCards(): List<AdminCardDto> = withContext(Dispatchers.IO) {
        unwrap(platform().adminCards())
    }

    suspend fun adminPayroll(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().adminPayroll())
    }

    suspend fun adminIdentity(): List<AdminIdentityRowDto> = withContext(Dispatchers.IO) {
        unwrap(platform().adminIdentity())
    }

    suspend fun adminGenerateIdentity(userId: Int, regenerate: Boolean): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().adminGenerateIdentity(userId, buildJsonObject {
                put("regenerate", regenerate)
            }))
        }

    suspend fun adminIdentityStatus(userId: Int, status: String): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().adminIdentityStatus(userId, buildJsonObject { put("status", status) }))
        }

    suspend fun adminBulkSummary(): JsonObject = withContext(Dispatchers.IO) {
        unwrap(platform().adminBulkSummary())
    }

    suspend fun adminBulkAccounts(count: Int, prefix: String, openingBalance: Double): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().adminBulkAccounts(buildJsonObject {
                put("count", count); put("prefix", prefix); put("opening_balance", openingBalance)
            }))
        }

    suspend fun adminBulkCards(userIds: List<Int>, cardType: String): JsonObject =
        withContext(Dispatchers.IO) {
            api.ensureCsrf()
            unwrap(platform().adminBulkCards(buildJsonObject {
                put("target", "selected"); put("card_type", cardType)
                put("user_ids", kotlinx.serialization.json.JsonArray(userIds.map {
                    kotlinx.serialization.json.JsonPrimitive(it)
                }))
            }))
        }

    suspend fun downloadPassbook(): File = withContext(Dispatchers.IO) {
        val response = api.service().downloadPassbook()
        if (!response.isSuccessful) throw ApiException(response.errorMessage(), "download_failed", response.code())
        writeDocument(response.body() ?: throw ApiException("Empty PDF", "empty_pdf"),
            "passbook-${System.currentTimeMillis()}.pdf")
    }

    suspend fun downloadCardPdf(type: String, number: String): File = withContext(Dispatchers.IO) {
        val response = api.service().downloadCardPdf(type, number)
        if (!response.isSuccessful) throw ApiException(response.errorMessage(), "download_failed", response.code())
        writeDocument(response.body() ?: throw ApiException("Empty PDF", "empty_pdf"),
            "card-$type-${number.takeLast(4)}.pdf")
    }

    private fun writeDocument(body: ResponseBody, filename: String): File {
        val directory = File(appContext.cacheDir, "documents").apply { mkdirs() }
        val file = File(directory, filename)
        body.byteStream().use { input ->
            FileOutputStream(file).use { output -> input.copyTo(output) }
        }
        return file
    }

    private fun <T> unwrap(response: Response<ApiEnvelope<T>>): T {
        val body = response.body()
        if (!response.isSuccessful || body?.success != true) {
            throw ApiException(
                body?.error?.message ?: response.errorMessage(),
                body?.error?.code ?: "http_error",
                response.code(),
            )
        }
        return body.data ?: throw ApiException("The server returned no data", "empty_response")
    }
}
