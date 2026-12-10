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
import kotlinx.serialization.json.*

@Composable
fun GamesScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var games by remember { mutableStateOf<List<GameDto>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var selected by remember { mutableStateOf<GameDto?>(null) }
    var profile by remember { mutableStateOf<JsonObject?>(null) }
    var history by remember { mutableStateOf<List<JsonObject>>(emptyList()) }
    var leaders by remember { mutableStateOf<List<JsonObject>>(emptyList()) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            games = viewModel.repository.games()
            profile = viewModel.repository.gameProfile()
            history = viewModel.repository.gameHistory(10)
            leaders = viewModel.repository.gameLeaderboard()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Games", onBack = onBack)
        when {
            loading -> LoadingPane(label = "Loading games...")
            error != null && games.isEmpty() -> ErrorPane(error!!) { refresh++ }
            else -> Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
                message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
                error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
                profile?.let { p ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                        Column(Modifier.padding(14.dp)) {
                            Text("Your gaming profile", style = MaterialTheme.typography.titleMedium)
                            Text("${p["plays"]?.jsonPrimitive?.intOrNull ?: 0} rounds · " +
                                "${p["wins"]?.jsonPrimitive?.intOrNull ?: 0} wins · " +
                                "best ${p["best_score"]?.jsonPrimitive?.content ?: "0"}",
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Text("Rewards earned: ${p["total_reward"]?.jsonPrimitive?.content ?: "0"} BRAD",
                                color = CfbMint)
                            val achievements = p["achievements"]?.jsonArray
                            achievements?.forEach { item ->
                                val obj = item.jsonObject
                                if (obj["earned"]?.jsonPrimitive?.content == "true") {
                                    Text("🏆 ${obj["name"]?.jsonPrimitive?.content.orEmpty()}",
                                        style = MaterialTheme.typography.labelSmall)
                                }
                            }
                        }
                    }
                }
                if (leaders.isNotEmpty()) {
                    Text("Leaderboard", style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.padding(top = 8.dp))
                    leaders.take(5).forEach { row ->
                        val obj = row.jsonObject
                        Row(Modifier.fillMaxWidth().padding(vertical = 3.dp),
                            horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("#${obj["rank"]?.jsonPrimitive?.content ?: "?"} " +
                                (obj["username"]?.jsonPrimitive?.content ?: "Player"))
                            Text("${obj["score"]?.jsonPrimitive?.content ?: "0"} pts",
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                if (history.isNotEmpty()) {
                    Text("Recent rounds", style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.padding(top = 8.dp))
                    history.take(5).forEach { row ->
                        val obj = row.jsonObject
                        Row(Modifier.fillMaxWidth().padding(vertical = 2.dp),
                            horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(obj["game_name"]?.jsonPrimitive?.content ?: "Game",
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Text("${obj["score"]?.jsonPrimitive?.content ?: "0"} · " +
                                (obj["platform"]?.jsonPrimitive?.content ?: "android"),
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                if (games.isEmpty()) EmptyPane("No games available")
                games.forEach { game ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Row(Modifier.padding(14.dp), horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(game.name, style = MaterialTheme.typography.titleMedium)
                                Text(game.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    style = MaterialTheme.typography.bodySmall)
                            }
                            TextButton(onClick = { selected = game }) { Text("Play") }
                        }
                    }
                }
                Spacer(Modifier.height(20.dp))
            }
        }
    }

    selected?.let { game ->
        if (game.id == "trivia") {
            TriviaDialog(viewModel, { selected = null }) { message = it; refresh++ }
            return@let
        }
        GameDialog(game, { selected = null }, { body ->
            scope.launch {
                runCatching { viewModel.repository.playGame(game.id, body) }
                    .onSuccess { message = gameResult(it); refresh++ }
                    .onFailure { error = it.message }
            }
        }, { score ->
            scope.launch {
                runCatching { viewModel.repository.completeGame(game.id, score) }
                    .onSuccess { message = gameResult(it); refresh++ }
                    .onFailure { error = it.message }
            }
        }, {
            scope.launch {
                runCatching { viewModel.repository.spinWheel() }
                    .onSuccess { message = gameResult(it); refresh++ }
                    .onFailure { error = it.message }
            }
        }, { token, answers ->
            scope.launch {
                runCatching { viewModel.repository.awardTrivia(token, answers) }
                    .onSuccess { message = gameResult(it); refresh++ }
                    .onFailure { error = it.message }
            }
        }, {
            scope.launch {
                runCatching { viewModel.repository.trivia() }
                    .onSuccess { message = it.toString() }
                    .onFailure { error = it.message }
            }
        })
    }
}

private fun gameResult(obj: JsonObject): String = obj.entries.joinToString(" · ") { (key, value) ->
    "${key.replace('_', ' ')}: ${value.toString().trim('"')}"
}.take(300)

@Composable
private fun GameDialog(game: GameDto, onDismiss: () -> Unit,
                       onPlay: (JsonObject) -> Unit, onComplete: (Int) -> Unit,
                       onSpin: () -> Unit, onAwardTrivia: (String, List<Int>) -> Unit,
                       onLoadTrivia: () -> Unit) {
    var bet by remember { mutableStateOf("10") }
    var choice by remember { mutableStateOf("heads") }
    var guess by remember { mutableStateOf("1") }
    var score by remember { mutableStateOf("1") }
    var triviaToken by remember { mutableStateOf("") }
    var questions by remember { mutableStateOf<List<Pair<String, List<String>>>>(emptyList()) }
    val answers = remember { mutableStateMapOf<Int, Int>() }

    LaunchedEffect(game.id) {
        if (game.id == "trivia") {
            // The screen loads questions through the parent callback; users can
            // also submit a fresh attempt from the button below.
        }
    }

    AlertDialog(onDismissRequest = onDismiss, title = { Text(game.name) }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            Text(game.description, color = MaterialTheme.colorScheme.onSurfaceVariant)
            when (game.kind) {
                "bet" -> {
                    CfbTextField(bet, { bet = it }, "Bet", keyboardType = KeyboardType.Decimal)
                    if (game.id == "coin-flip") {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            FilterChip(selected = choice == "heads", onClick = { choice = "heads" }, label = { Text("Heads") })
                            FilterChip(selected = choice == "tails", onClick = { choice = "tails" }, label = { Text("Tails") })
                        }
                    } else if (game.id == "dice-roll") {
                        CfbTextField(guess, { guess = it }, "Guess 1-6", keyboardType = KeyboardType.Number)
                    } else if (game.id == "lucky-number") {
                        CfbTextField(guess, { guess = it }, "Guess 1-10", keyboardType = KeyboardType.Number)
                    }
                }
                "fixed" -> Text("Opening a box costs 100 BRAD.")
                "daily" -> Text("One free spin per day.")
                "skill" -> {
                    Text("Play the game, then submit your score. Rewards are server-capped and once per day.",
                        style = MaterialTheme.typography.bodySmall)
                    CfbTextField(score, { score = it }, "Score", keyboardType = KeyboardType.Number)
                }
                "trivia" -> {
                    Text("Load a fresh trivia attempt, choose answers, then submit.")
                    TextButton(onClick = onLoadTrivia) { Text("Load questions") }
                }
                "state" -> Text("Your saved game state is stored on the server. Open the game and save progress.")
                else -> Text("This tool is available on the web dashboard.")
            }
        }
    }, confirmButton = {
        when (game.kind) {
            "bet" -> TextButton(onClick = {
                onPlay(buildJsonObject {
                    put("bet", bet.toDoubleOrNull() ?: 0.0)
                    if (game.id == "coin-flip") put("choice", choice)
                    if (game.id == "dice-roll" || game.id == "lucky-number") put("guess", guess.toIntOrNull() ?: 0)
                })
            }) { Text("Play") }
            "fixed" -> TextButton(onClick = { onPlay(buildJsonObject { }) }) { Text("Open box") }
            "daily" -> TextButton(onClick = onSpin) { Text("Spin") }
            "skill" -> TextButton(onClick = { onComplete(score.toIntOrNull() ?: 0) }) { Text("Submit score") }
            "trivia" -> TextButton(onClick = { onLoadTrivia() }) { Text("Load") }
            else -> TextButton(onClick = onDismiss) { Text("Close") }
        }
    }, dismissButton = { TextButton(onClick = onDismiss) { Text("Close") } })
}

@Composable
private fun TriviaDialog(viewModel: AppViewModel, onDismiss: () -> Unit, onFinished: (String) -> Unit) {
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var token by remember { mutableStateOf("") }
    var questions by remember { mutableStateOf<List<Pair<String, List<String>>>>(emptyList()) }
    val answers = remember { mutableStateMapOf<Int, Int>() }
    var busy by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        runCatching {
            val obj = viewModel.repository.trivia()
            token = obj["token"]?.jsonPrimitive?.content ?: ""
            questions = obj["questions"]?.jsonArray?.map { item ->
                val q = item.jsonObject
                q["question"]?.jsonPrimitive?.content.orEmpty() to
                    q["options"]?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty()
            }.orEmpty()
        }.onFailure { error = it.message }
        loading = false
    }

    AlertDialog(onDismissRequest = onDismiss, title = { Text("Financial trivia") }, text = {
        when {
            loading -> Text("Loading questions...")
            error != null -> Text(error!!)
            else -> Column(Modifier.verticalScroll(rememberScrollState())) {
                questions.forEachIndexed { index, (question, options) ->
                    Text(question, style = MaterialTheme.typography.titleSmall,
                        modifier = Modifier.padding(top = 8.dp))
                    options.forEachIndexed { optionIndex, option ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            RadioButton(selected = answers[index] == optionIndex,
                                onClick = { answers[index] = optionIndex })
                            Text(option, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
        }
    }, confirmButton = {
        TextButton(enabled = !busy && questions.isNotEmpty(), onClick = {
            scope.launch {
                busy = true
                runCatching {
                    viewModel.repository.awardTrivia(token,
                        questions.indices.map { answers[it] ?: -1 })
                }.onSuccess {
                    onFinished(gameResult(it))
                    onDismiss()
                }.onFailure { error = it.message }
                busy = false
            }
        }) { Text(if (busy) "Scoring..." else "Submit answers") }
    }, dismissButton = { TextButton(onClick = onDismiss) { Text("Close") } })
}
