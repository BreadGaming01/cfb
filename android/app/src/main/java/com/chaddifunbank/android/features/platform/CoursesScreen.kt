package com.chaddifunbank.android.features.platform

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.chaddifunbank.android.core.*
import com.chaddifunbank.android.ui.components.*
import com.chaddifunbank.android.ui.theme.CfbGold
import com.chaddifunbank.android.ui.theme.CfbMint
import kotlinx.coroutines.launch

@Composable
fun CoursesScreen(viewModel: AppViewModel, onBack: () -> Unit) {
    val session = viewModel.state.collectAsStateWithLifecycle().value
    val scope = rememberCoroutineScope()
    var courses by remember { mutableStateOf<List<CourseDto>>(emptyList()) }
    var mine by remember { mutableStateOf(CoursesMyDto()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var refresh by remember { mutableStateOf(0) }
    var createOpen by remember { mutableStateOf(false) }
    var tab by remember { mutableStateOf(0) }

    LaunchedEffect(refresh, session.user?.id) {
        if (session.user == null) return@LaunchedEffect
        loading = true; error = null
        runCatching {
            courses = viewModel.repository.courses()
            mine = viewModel.repository.myCourses()
        }.onFailure { error = it.message }
        loading = false
    }

    Column(Modifier.fillMaxSize()) {
        CfbTopBar("Courses", onBack = onBack, actions = {
            TextButton(onClick = { createOpen = true }) { Text("Create") }
        })
        if (loading) { LoadingPane(label = "Loading courses..."); return@Column }
        if (error != null && courses.isEmpty()) { ErrorPane(error!!) { refresh++ }; return@Column }
        Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = tab == 0, onClick = { tab = 0 }, label = { Text("All courses") })
            FilterChip(selected = tab == 1, onClick = { tab = 1 }, label = { Text("My learning") })
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp)) {
            message?.let { Text(it, color = CfbMint, modifier = Modifier.padding(vertical = 6.dp)) }
            error?.let { ErrorBanner(it, onDismiss = { error = null }); Spacer(Modifier.height(8.dp)) }
            if (tab == 0) {
                if (courses.isEmpty()) EmptyPane("No courses yet")
                courses.forEach { course ->
                    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
                        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
                        Column(Modifier.padding(14.dp)) {
                            Text(course.name, style = MaterialTheme.typography.titleMedium)
                            Text(course.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                style = MaterialTheme.typography.bodySmall)
                            Text("By ${course.creator ?: "CFB"} · ${course.enrollmentCount} students",
                                color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
                            Row(Modifier.fillMaxWidth().padding(top = 6.dp), horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically) {
                                Text(if (course.price > 0) formatMoney(course.price) else "Free", color = CfbGold)
                                TextButton(enabled = !course.enrolled, onClick = {
                                    scope.launch {
                                        runCatching {
                                            if (course.price > 0) viewModel.repository.checkoutCourse(course.id, "balance")
                                            else viewModel.repository.enrollCourse(course.id)
                                        }.onSuccess { message = "Enrolled in ${course.name}"; refresh++ }
                                            .onFailure { error = it.message }
                                    }
                                }) { Text(if (course.enrolled) "Enrolled" else if (course.price > 0) "Buy" else "Enroll") }
                            }
                        }
                    }
                }
            } else {
                SectionTitle("Enrolled")
                if (mine.enrolled.isEmpty()) EmptyPane("No enrolled courses")
                mine.enrolled.forEach { CourseRow(it.course, "Enrolled") }
                SectionTitle("Created by you")
                if (mine.created.isEmpty()) EmptyPane("You have not created a course")
                mine.created.forEach { CourseRow(it, "Creator") }
            }
            Spacer(Modifier.height(20.dp))
        }
    }

    if (createOpen) CreateCourseDialog({ createOpen = false }) { name, desc, price ->
        scope.launch {
            runCatching { viewModel.repository.createCourse(name, desc, price) }
                .onSuccess { createOpen = false; message = "Course created"; refresh++ }
                .onFailure { error = it.message }
        }
    }
}

@Composable
private fun CourseRow(course: CourseDto, badge: String) {
    val uri = LocalUriHandler.current
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        shape = RoundedCornerShape(16.dp), modifier = Modifier.fillMaxWidth().padding(vertical = 5.dp)) {
        Column(Modifier.padding(14.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(course.name, style = MaterialTheme.typography.titleMedium)
                StatusPill(badge)
            }
            Text(course.description, color = MaterialTheme.colorScheme.onSurfaceVariant,
                style = MaterialTheme.typography.bodySmall)
            course.content.forEach { content ->
                TextButton(onClick = { content.url?.let { uri.openUri(it) } }) {
                    Text("${content.type.replaceFirstChar { it.uppercase() }} · ${content.title}")
                }
            }
        }
    }
}

@Composable
private fun CreateCourseDialog(onDismiss: () -> Unit, onSubmit: (String, String, Double) -> Unit) {
    var name by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var price by remember { mutableStateOf("0") }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("Create a course") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            CfbTextField(name, { name = it }, "Course name")
            Spacer(Modifier.height(8.dp))
            CfbTextField(description, { description = it }, "Description")
            Spacer(Modifier.height(8.dp))
            CfbTextField(price, { price = it }, "Price (0 for free)", keyboardType = KeyboardType.Decimal)
        }
    }, confirmButton = {
        TextButton(onClick = { onSubmit(name, description, price.toDoubleOrNull() ?: 0.0) }) { Text("Create") }
    }, dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } })
}
