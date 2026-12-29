/*
 * platform indepent driver interface
 *
 * Coypritht (c) 2017 Goodix
 */
#include <linux/delay.h>
#include <linux/workqueue.h>
#include <linux/of_gpio.h>
#include <linux/gpio.h>
#include <linux/regulator/consumer.h>
#include <linux/timer.h>
#include <linux/err.h>

#include "gf_spi.h"

#if defined(USE_SPI_BUS)
#include <linux/spi/spi.h>
#include <linux/spi/spidev.h>
#elif defined(USE_PLATFORM_BUS)
#include <linux/platform_device.h>
#endif

int ysl_gf_parse_dts(struct gf_dev *gf_dev)
{
	int rc;
	struct device *dev = &gf_dev->spi->dev;
	struct device_node *np = dev->of_node;

	gf_dev->reset_gpio = of_get_named_gpio(np, "goodix,gpio_reset", 0);
	if (gf_dev->reset_gpio < 0)
		return gf_dev->reset_gpio;
	gf_dev->irq_gpio = of_get_named_gpio(np, "goodix,gpio_irq", 0);
	if (gf_dev->irq_gpio < 0)
		return gf_dev->irq_gpio;
	gf_dev->pwr_gpio = of_get_named_gpio(np, "goodix,gpio_pwr", 0);
	if (gf_dev->pwr_gpio < 0)
		return gf_dev->pwr_gpio;

	rc = devm_gpio_request_one(dev, gf_dev->reset_gpio, GPIOF_OUT_INIT_LOW,
				   "goodix_reset");
	if (rc)
		return rc;
	rc = devm_gpio_request_one(dev, gf_dev->irq_gpio, GPIOF_IN, "goodix_irq");
	if (rc)
		return rc;
	return devm_gpio_request_one(dev, gf_dev->pwr_gpio, GPIOF_OUT_INIT_LOW,
				     "goodix_power");
}

int ysl_gf_power_on(struct gf_dev *gf_dev)
{
	gpio_set_value(gf_dev->pwr_gpio, 1);
	msleep(10);
	return 0;
}

int ysl_gf_power_off(struct gf_dev *gf_dev)
{
	gpio_set_value(gf_dev->pwr_gpio, 0);
	return 0;
}

int ysl_gf_hw_reset(struct gf_dev *gf_dev, unsigned int delay_ms)
{
	if (gf_dev == NULL) {
		pr_info("Input buff is NULL.\n");
		return -1;
	}
	gpio_direction_output(gf_dev->reset_gpio, 0);
	gpio_set_value(gf_dev->reset_gpio, 0);
	mdelay(3);
	gpio_set_value(gf_dev->reset_gpio, 1);
	mdelay(delay_ms);
	return 0;
}

int ysl_gf_irq_num(struct gf_dev *gf_dev)
{
	if (gf_dev == NULL) {
		pr_info("Input buff is NULL.\n");
		return -1;
	} else {
		return gpio_to_irq(gf_dev->irq_gpio);
	}
}
