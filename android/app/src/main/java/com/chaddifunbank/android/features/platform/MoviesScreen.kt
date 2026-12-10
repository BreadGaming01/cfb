package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun MoviesScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var movies by remember { mutableStateOf<List<MovieDto>>(emptyList()) }
    var bookings by remember { mutableStateOf<List<MovieBookingDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var showtime by remember { mutableStateOf<MovieShowtimeDto?>(null) }
    var tab by remember { mutableStateOf(0) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            movies = viewModel.repository.movies()
            bookings = viewModel.repository.movieBookings()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Movies & tickets", onBack = onBack)
        if (loading) { LoadingPane(label = "Loading movies..."); return@Column }
        if (error != null && movies.isEmpty()) { ErrorPane(error!!) { refresh++ }; return@Column }
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = tab == 0, onClick = { tab = 0 }, label = { Text("Now showing") })
            FilterChip(selected = tab == 1, onClick = { tab = 1 }, label = { Text("My bookings") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            if (tab == 0) {
                if (movies.isEmpty()) EmptyPane("No movies showing")
                movies.forEach { movie ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Column(Modifier.padding(14.dp)) {
                            Text(movie.title, style = MaterialTheme.typography.titleMedium)
                            Text("${movie.rating} · ${movie.durationMinutes} min",
                                color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
                            Text(movie.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = MaterialTheme.typography.bodySmall)
                            movie.showtimes.forEach { show ->
                                TextButton(onClick = {
                                    scope.launch {
                                        runCatching { viewModel.repository.movieShowtime(show.id) }
                                            .onSuccess { showtime = it }.onFailure { error = it.message }
                                    }
                                }) { Text("${show.screen} · ${formatDate(show.startsAt)} · ${formatMoney(show.price)}") }
                            }
                        }
                    }
                }
            } else {
                if (bookings.isEmpty()) EmptyPane("No bookings yet")
                bookings.forEach { booking ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column(Modifier.weight(1f)) {
                                Text(booking.movie ?: "Movie", style = MaterialTheme.typography.titleMedium)
                                Text("${booking.code} · ${booking.seats.joinToString()}",
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(formatDate(booking.startsAt), style = MaterialTheme.typography.labelSmall)
                                Text(formatMoney(booking.total), color = CfbGold)
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                StatusPill(booking.status)
                                if (booking.status == "confirmed") {
                                    TextButton(onClick = {
                                        scope.launch {
                                            runCatching { viewModel.repository.cancelMovieBooking(booking.id) }
                                                .onSuccess { message = "Booking cancelled"; refresh++ }
                                                .onFailure { error = it.message }
                                        }
                                    }) { Text("Cancel") }
                                }
                            }
                        }
                    }
                }
            }
            Spacer(Modifier.height(20.dp))
        }
    }

    showtime?.let { detail ->
        SeatBookingDialog(detail, { showtime = null }) { seats, accessories, source, card, pin ->
            scope.launch {
                runCatching {
                    viewModel.repository.bookMovie(detail.showtime.id, seats, accessories, source, card, pin)
                }.onSuccess { message = "Booking confirmed"; showtime = null; refresh++ }
                    .onFailure { error = it.message }
            }
        }
    }
}

@Composable
private fun SeatBookingDialog(detail: MovieShowtimeDto, onDismiss: () -> Unit,
                              onBook: (List<String>, Map<Int, Int>, String, String, String) -> Unit) {
    var selected by remember { mutableStateOf(setOf<String>()) }
    var source by remember { mutableStateOf("balance") }
    var card by remember { mutableStateOf("") }
    var pin by remember { mutableStateOf("") }
    val accessoryQty = remember { mutableStateMapOf<Int, Int>() }
    AlertDialog(onDismissRequest = onDismiss,
        title = { Text(detail.movie.title.ifBlank { "Choose seats" }) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("${detail.showtime.screen} · ${formatDate(detail.showtime.startsAt)}",
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("Tap available seats (${formatMoney(detail.showtime.price)} each)",
                    style = MaterialTheme.typography.bodySmall)
                val cols = detail.showtime.cols.coerceAtLeast(1)
                detail.seats.chunked(cols).forEach { row ->
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        row.forEach { seat ->
                            FilterChip(selected = seat.seatLabel in selected,
                                enabled = seat.status == "available",
                                onClick = {
                                    selected = if (seat.seatLabel in selected) selected - seat.seatLabel
                                    else selected + seat.seatLabel
                                }, label = { Text(seat.seatLabel) })
                        }
                    }
                }
                if (detail.accessories.isNotEmpty()) {
                    SectionTitle("Snacks")
                    detail.accessories.forEach { accessory ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("${accessory.name} · ${formatMoney(accessory.price)}")
                            Row {
                                TextButton(onClick = {
                                    accessoryQty[accessory.id] = (accessoryQty[accessory.id] ?: 0) - 1
                                }) { Text("-") }
                                Text("${accessoryQty[accessory.id] ?: 0}")
                                TextButton(onClick = {
                                    accessoryQty[accessory.id] = (accessoryQty[accessory.id] ?: 0) + 1
                                }) { Text("+") }
                            }
                        }
                    }
                }
                SectionTitle("Payment source")
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("balance", "debit", "prepaid", "credit").forEach { option ->
                        FilterChip(selected = source == option, onClick = { source = option },
                            label = { Text(option) })
                    }
                }
                if (source != "balance") {
                    CfbTextField(card, { card = it }, "Card number", keyboardType = KeyboardType.Number)
                    CfbTextField(pin, { pin = it }, "Card PIN", keyboardType = KeyboardType.NumberPassword, password = true)
                }
            }
        },
        confirmButton = {
            TextButton(enabled = selected.isNotEmpty(), onClick = {
                onBook(selected.toList(), accessoryQty.filter { it.value > 0 }, source, card, pin)
            }) { Text("Book") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}
