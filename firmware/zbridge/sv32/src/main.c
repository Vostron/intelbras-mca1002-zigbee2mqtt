#include <osal.h>
#include <bsp.h>
#include <phy/rf_api.h>
#include <toolbox.h>

void zb_sv32_task(void *unused);

/*
 * O rf_table_init do SDK regrava a calibração do rádio na flash quando ela está em branco, e a volta ao
 * original não a recupera. Aqui a tabela padrão, se for preciso, fica só na RAM.
 */
static void radio_table_init(void)
{
    load_rf_table_from_flash();
    if (ssv_rf_table.boot_flag == 0xFF)
        build_default_rf_table(&ssv_rf_table);
    load_rf_table_to_mac(&ssv_rf_table);
}

void APP_Init(void)
{
    bsp_init();
    radio_table_init();
    OS_TaskCreate(zb_sv32_task, "zbridge", 2048, NULL, OS_TASK_MIDDLE_PRIO, NULL);
    OS_StartScheduler();
}
